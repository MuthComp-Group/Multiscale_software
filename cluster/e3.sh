#!/usr/bin/env bash
# E3 (REALLOCATION.md, the final goal): example_couette from one 64-core A100
# node, its scripts as written except their run length, 50,000 exchanges by
# default (owner, 2026-10-16; the scripts run 10,000). The scripts are copied
# into the result directory with only their production run line scaled
# (inputs/, the change in inputs.diff) and the data they read linked:
#
#   auto    the user's own line, -np auto with growth on and no developer
#           option: the controller picks every count, growing into idle nodes
#           in whole-node steps, one boundary taking as many nodes as the
#           trust region admits (2x the largest count measured; owner,
#           2026-10-20), while the step's predicted saving over the rest of the
#           run repays its transition plus the saving the satellite's wait
#           defers (P1.1), and stopping where it no longer does, where md
#           stops getting faster, or at the balance (no farther than the
#           first candidate at or above the count where md meets the GPU's
#           pace; owner, 2026-10-29).
#   static  the count -np auto starts at (the derived start, 62 on a 64-core
#           node) on the job's node for the whole run (--no-grow, one
#           segment): the user's line without growth, the one-node baseline
#           the growth is measured against. E3's first job (17472144) ran it
#           at 60 = 5x4x3, whose split of the non-periodic z left md ranks
#           unequal: 11% slower than 62 = 31x2x1. One launch is fair here: its
#           start-up transient (about 300 cycles, up to 6% slower) is the one
#           auto's first segment shows, and E0's launch effect on the GPU
#           rank's MUI work does not appear (E3's second and third jobs).
#   plain   the static run's line under mpirun alone, without mscouple
#           (run_plain, lib.sh; owner, 2026-11-09): the same count,
#           executables, LAMMPS options and binding, the GPU peer first with
#           its log named as Manager.command launches it, so every rank takes
#           the static run's core, and the scripts' own run lines in one
#           launch. It is the run a user makes without mscouple, and it
#           measures what mscouple costs a run whose count never changes: the
#           static run goes in chunks of the 20-exchange starting window and
#           was 5% slower per exchange than auto's 62-rank segment in job
#           19401733. Not in the default E3_RUNS: E3_RUNS=plain runs it alone.
#   plain_sized  the ordinary launch sized from the start (2026-11-19, after
#           the paper's final read): plain's line at E3_SIZED md ranks (242,
#           where the paper's run ended) over every node of the job, which
#           cluster/job_e3_sized.slurm asks for as the static job the growth
#           stands in for (the GPU node and three CPU nodes, the request
#           cluster/queue_survey.sh probed). mpirun starts the ranks over ssh
#           from a hostfile, as mscouple's manager starts a segment over
#           several nodes (sized_launch below), the first node one slot short,
#           so the ranks take the cores of an mscouple segment at that count
#           on these nodes. It measures what the paper predicted until then
#           (412 s at 242 ranks) and, submitted with an auto job, the queue
#           wait of the larger reservation on the same day. It runs alone in
#           its job (E3_RUNS=plain_sized, the job script's default).
#   plain_heap, lib, lib_both  diagnostics of the 2.9% pair-time gap
#           between plain and static (2026-11-16): plain's line with LAMMPS's
#           arrays taken from the heap (glibc's mmap threshold at 32 MiB), and
#           with the MD peer (lib) or both peers (lib_both) run by LAMMPS's
#           Python module in one file call (cluster/lib_md.py, the
#           communicator split as the driver splits it), so without the
#           driver's chunks, telemetry and replay.
#   plain_monitor, plain_chunks, plain_chunks_monitor  diagnostics of
#           2026-11-17, after job 20750317 left the gap to the driver alone:
#           plain's line on input variants whose fix mui writes its telemetry
#           (monitor <peer>_monitor.jsonl window 20), whose production runs in
#           chunks of 20 exchanges (run C pre no in a LAMMPS loop, post yes),
#           or both, without the driver.
#   plain_core63, driver, driver_core63  diagnostics of 2026-11-17, after
#           job 20895727 cleared the telemetry and the chunks: plain with a
#           stand-in for the manager's thread on CPU 63 (core63_start), and
#           mscouple's drivers under mpirun alone, without the manager, with
#           and without that stand-in.
#   lib_import, lib_lines, driver_md  diagnostics of 2026-11-17, after job
#           20905470 left the gap to the driver itself (driver -2.1%, the
#           stand-in on CPU 63 nothing; the MD minimization is 1% faster in
#           pair and 6% in bond in every driver run, so it is there before any
#           chunk or telemetry): lib with mscouple's driver module imported
#           first (lib_md.py --import-driver), lib with the script issued line
#           by line as the driver replays it (--lines), and the driver for the
#           MD peer only, the GPU peer as plain launches it. The MD peer of
#           lib, lib_import, lib_lines, driver_md and driver records where
#           LAMMPS's arrays lie on each rank (layout.jsonl; lib_md.py --layout,
#           cluster/layout_probe.py, which runs the driver unchanged).
#   plain_mmap, lib_mmap, driver_mmap  diagnostics of 2026-11-18, after job
#           20951441 tied the gap to where glibc's malloc puts LAMMPS's
#           per-atom arrays (without the driver every rank holds x, v and f
#           back to back in the heap, f 64 bytes past x modulo 4 KiB; the
#           driver's activity before read_data moves x about 120 KB away;
#           lib_lines moved it on 25 of 62 ranks and gained half): plain, lib
#           and driver with glibc's mmap threshold fixed at 256 KiB for the MD
#           peer (MALLOC_MMAP_THRESHOLD_, `env` before its command), so that x,
#           v and f (384 KiB each here) get mappings of their own, each at the
#           same place in its first page. Nothing else changes: the same
#           commands, the same process types. plain_alloc is plain with
#           cluster/alloc_log.c preloaded into the MD peer, which writes where
#           the lmp executable's large reallocs land (alloc.<pid>.txt: x, v and
#           f are the first three of 393,216 bytes) and allocates nothing
#           itself; plain_mmap preloads it too.
#           E3_PROBE=1 runs cluster/proc_probe.py beside every run but auto and
#           static: 90 s in, the MD processes' memory maps, and, where perf may
#           count a user's own processes, 30 s of their 4K-aliasing counts
#           (RUN/proc/).
#
# auto runs first, so its result survives a job cut short. After it, the
# satellites' nodes and Slurm's account of them are kept beside the runs
# (satellite_record, lib.sh). Every run shows each rank's cores in
# coupling.log (--report-bindings, or --display bind with Open MPI 5).
#
# Environment: E3_DIR (default cluster/results/e3_<job id>), E3_RUNS (default
# "auto static"; any of auto, static, plain, plain_sized, plain_heap, lib, lib_both, plain_monitor,
# plain_chunks, plain_chunks_monitor, plain_core63, driver, driver_core63, lib_import, lib_lines,
# driver_md, plain_mmap, lib_mmap, driver_mmap and plain_alloc, in the order given), E3_PROBE (default 0; 1 runs
# cluster/proc_probe.py beside the runs other than auto and static),
# E3_EXCHANGES (default 50000; a multiple of the scripts'
# run lines over their 10,000 exchanges), E3_STATIC (md ranks of the static
# and plain runs, default the derived start the auto run launches at),
# E3_SIZED (md ranks of plain_sized, default 242), E3_SIZED_BOUND_MS (its
# bound, default 15 ms per exchange plus 5 minutes), E3_PROFILES (default 0;
# 1 switches on the scripts' own velocity profile output in the copies every
# run of the job reads: the lines `compute cc1`, `compute mychunk` and the
# vx `fix ... ave/chunk ... file` that example_couette carries commented out
# and example_couette_wide carries switched on, uncommented in inputs/ and
# shown in inputs.diff; the profiles land beside each run's logs, one file
# per segment under mscouple, and such a job's timings are not compared with
# those of jobs without them) and
# E3_FIRST_NODES (default none; 2026-11-23: a Slurm host list such as node0422:
# until the auto run's first satellite is submitted, or E3_FIRST_NODES_S seconds
# after its start, default 300, whichever comes first, its manager sees every
# other node as fully allocated, so its first growth can only land on these;
# a fault injection that steers the growth onto nodes known to be slow, to
# exercise the slow-host test and the replacement, first_nodes_gate below;
# mscouple is not changed), E3_FIRST_NODES_WAIT (default 0; minutes the job
# waits before the auto run, holding its node, for one of those nodes to have
# free cores, first_nodes_free below; the time limit must allow for it) and
# E3_INPUTS (the directory of in.md, in.dpd and their data, default
# example_couette). A run an earlier job with the same E3_DIR finished is kept
# when the settings match (lib_guard_settings, as in e0.sh and e1.sh). Each
# run is bounded at E3_BOUND_MS (default 75) ms per exchange plus 10
# minutes, the static run's time with room to spare for example_couette;
# example_couette_wide's static run is predicted at 110-125 ms per exchange
# and needs 150.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

runs="${E3_RUNS:-auto static}"
exchanges="${E3_EXCHANGES:-50000}"
static_ranks="${E3_STATIC:-}"
bound_ms="${E3_BOUND_MS:-75}"
sized_ranks="${E3_SIZED:-242}"
sized_bound_ms="${E3_SIZED_BOUND_MS:-15}"
profiles="${E3_PROFILES:-0}"
first_nodes_s="${E3_FIRST_NODES_S:-300}"
first_nodes_wait="${E3_FIRST_NODES_WAIT:-0}"
for value in "${exchanges}" "${bound_ms}" "${sized_ranks}" "${sized_bound_ms}" "${first_nodes_s}" "${first_nodes_wait}" \
             ${static_ranks:+"${static_ranks}"}; do
    [[ "${value}" =~ ^[0-9]+$ ]] || { echo "e3.sh: '${value}' is not a whole number (E3_* settings)" >&2; exit 1; }
done
[[ "${profiles}" == 0 || "${profiles}" == 1 ]] || { echo "e3.sh: E3_PROFILES is 0 or 1, not '${profiles}'" >&2; exit 1; }
# E3_FIRST_NODES: the host list expanded without a Slurm call (cluster/sized_hosts.py)
first_nodes=""
if [[ -n "${E3_FIRST_NODES:-}" ]]; then
    first_nodes="$(python -c 'import sys; sys.path.insert(0, sys.argv[1]); from sized_hosts import expand_hostlist; print(" ".join(expand_hostlist(sys.argv[2])))' \
                   "$(dirname "${BASH_SOURCE[0]}")" "${E3_FIRST_NODES}")" \
        || { echo "e3.sh: E3_FIRST_NODES '${E3_FIRST_NODES}' is not a host list" >&2; exit 1; }
    for value in ${first_nodes}; do
        [[ "${value}" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "e3.sh: E3_FIRST_NODES: '${value}' is not a node name" >&2; exit 1; }
    done
fi
stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
lib_init "${E3_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/e3_${stamp}}" e3
source_dir="$(cd "${E3_INPUTS:-${repo_root}/example_couette}" && pwd)"
[[ -f "${source_dir}/in.md" && -f "${source_dir}/in.dpd" ]] || { log "no in.md and in.dpd in ${source_dir}"; exit 1; }

job_files=(env.txt code_md5.txt git_diff.txt slurm_env.txt scontrol.txt alloc_nogrow.json alloc_grow.json
           settings.json report.txt satellite_nodes.txt satellites.txt inputs.diff hosts.plain_sized sized.json)
lib_keep_earlier "${job_files[@]}"
# the md ceiling and derived start of this job; the start is the static run's default count. A job that
# runs plain_sized alone needs neither, and mscouple's allocation reads the nodes of one job, not the
# parts of a heterogeneous one
if [[ "${runs}" == plain_sized ]]; then
    ceiling=0
    start=0
else
    lib_ceiling
fi
static_ranks="${static_ranks:-${start}}"
# before the copy below rewrites inputs/: a refused resubmission leaves the kept runs' copy as it was
# (sized_ranks and profiles are recorded only where they apply, so the settings of the jobs before
# 2026-11-19 compare as they did)
python -c 'import json, sys
s = dict(zip(("inputs", "exchanges", "static_ranks", "runs"), (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4].split())))
if "plain_sized" in s["runs"]:
    s["sized_ranks"] = int(sys.argv[6])
if sys.argv[7] == "1":
    s["profiles"] = True
if sys.argv[8]:
    s["first_nodes"], s["first_nodes_s"] = sys.argv[8].split(), int(sys.argv[9])
json.dump(s, open(sys.argv[5], "w"), indent=1)' \
    "${source_dir}" "${exchanges}" "${static_ranks}" "${runs}" "${out_dir}/settings.json" "${sized_ranks}" "${profiles}" \
    "${first_nodes}" "${first_nodes_s}"
lib_guard_settings "auto static plain plain_sized plain_heap lib lib_both plain_monitor plain_chunks plain_chunks_monitor plain_core63 driver driver_core63 lib_import lib_lines driver_md plain_mmap lib_mmap driver_mmap plain_alloc" "${job_files[@]}"

# The scripts as written, run longer: each one's single production run line scaled
# from the 10,000 exchanges example_couette runs (owner decision 5) to E3_EXCHANGES;
# the files they read (read_data, read_restart, include, molecule) are linked.
run_from="${out_dir}/inputs"
python - "${source_dir}" "${run_from}" "${exchanges}" "${out_dir}/inputs.diff" "${profiles}" <<'PY'
import difflib, os, pathlib, re, sys
src, dst, exchanges, diff_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
profiles = sys.argv[5] == "1"
SOURCE_EXCHANGES = 10000
# E3_PROFILES=1: the scripts' own velocity profile output, commented out in example_couette and switched
# on in example_couette_wide: the chunk computes and the vx fix ave/chunk that writes a file
PROFILE_OFF = re.compile(r"(?m)^#[ \t]*((?:compute[ \t]+(?:cc1|mychunk)|fix[ \t]+\S+[ \t]+all[ \t]+ave/chunk[ \t]+.*\bvx\b)[ \t].*)$")
PROFILE_ON = (("compute cc1", re.compile(r"(?m)^[ \t]*compute[ \t]+cc1[ \t]")),
              ("fix ... ave/chunk ... vx ... file", re.compile(r"(?m)^[ \t]*fix[ \t]+\S+[ \t]+all[ \t]+ave/chunk[ \t].*\bvx\b.*\bfile[ \t]+\S+")))
dst.mkdir(parents=True, exist_ok=True)
diff, needed = [], set()
for name in ("in.md", "in.dpd"):
    text = (src / name).read_text()
    runs = list(re.finditer(r"(?m)^(\s*run\s+)(\d+)(\s*)$", text))
    if len(runs) != 1:
        sys.exit(f"e3.sh: {src / name} has {len(runs)} run lines; expected its one production run")
    steps = int(runs[0].group(2))
    if steps * exchanges % SOURCE_EXCHANGES:
        sys.exit(f"e3.sh: {name}: run {steps} does not scale to {exchanges} exchanges")
    new = text[:runs[0].start(2)] + str(steps * exchanges // SOURCE_EXCHANGES) + text[runs[0].end(2):]
    if profiles:
        new = PROFILE_OFF.sub(r"\1", new)
        for what, pattern in PROFILE_ON:
            found = len(pattern.findall(new))
            if found != 1:
                sys.exit(f"e3.sh: E3_PROFILES=1: {src / name} has {found} lines '{what}' once its commented "
                         f"profile lines are switched on; expected one")
    (dst / name).write_text(new)
    diff += difflib.unified_diff(text.splitlines(True), new.splitlines(True), str(src / name), str(dst / name))
    for m in re.finditer(r"(?m)^\s*(?:read_data|read_restart|include|molecule\s+\S+)\s+(\S+)", text):
        needed.add(m.group(1))
for name in sorted(needed):
    if "$" in name or "/" in name:
        sys.exit(f"e3.sh: input '{name}' is not a plain file name beside the scripts; link it by hand")
    if not (src / name).exists():
        sys.exit(f"e3.sh: {src / name}, read by the scripts, is missing")
    link = dst / name
    if link.is_symlink() or link.exists():
        link.unlink()
    os.symlink(src / name, link)
pathlib.Path(diff_path).write_text("".join(diff))
PY

lib_provenance mscouple/*.py mscouple/src/* "${source_dir#"${repo_root}/"}"/in.* "${run_from}"/in.* cluster/env.sh \
    cluster/lib.sh cluster/e3.sh cluster/e3_report.py cluster/e1_report.py cluster/e0_report.py cluster/size_report.py \
    cluster/job_e3.slurm cluster/job_e3_sized.slurm cluster/sized_hosts.py
lib_load_sampler
trap lib_stop_sampler EXIT
e3_start="$(date +%Y-%m-%dT%H:%M:%S)"     # sacct's window for the satellites

bound=$(( exchanges * bound_ms / 1000 + 600 ))
sized_bound=$(( exchanges * sized_bound_ms / 1000 + 300 ))
log "E3: inputs ${source_dir} at ${exchanges} exchanges (inputs.diff); runs ${runs}; md rank ceiling ${ceiling}," \
    "derived start ${start} on this job; static and plain at ${static_ranks}; each run bounded at ${bound} s" \
    "(plain_sized: ${sized_ranks} md ranks, bounded at ${sized_bound} s); profile output $( (( profiles )) && echo on || echo "as the scripts have it")" \
    "${first_nodes:+; first growth of the auto run steered onto ${first_nodes} (E3_FIRST_NODES, at most ${first_nodes_s} s)}"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"
# each rank's cores in coupling.log, the md ranks on a satellite included (Open MPI 5
# replaced --report-bindings with --display bind)
case "$(mpirun --version 2>/dev/null | head -1)" in
    *"Open MPI) 4."*) bindings=(--report-bindings) ;;
    *"Open MPI)"*)    bindings=(--display bind) ;;
    *)                bindings=() ;;
esac
peers=(-in in.md : -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd)

# core63_start / core63_stop: a stand-in for the manager's pinned thread (2026-11-17): a process
# on CPU 63, the core mscouple's manager pins itself to and the plain runs leave idle, that wakes
# every 0.5 s as the manager's poll does
core63_start() {
    taskset -c 63 python -c 'import time
while True:
    time.sleep(0.5)' &
    core63_pid=$!
}
core63_stop() {
    if [[ -n "${core63_pid:-}" ]]; then
        kill "${core63_pid}" 2>/dev/null || true
        wait "${core63_pid}" 2>/dev/null || true
        core63_pid=
    fi
}

# the MD peer's command prefix of the *_mmap runs (2026-11-18): glibc's mmap threshold fixed at 256 KiB, so
# that each of LAMMPS's 384 KiB per-atom coordinate arrays gets a mapping of its own
mmap_env=(env MALLOC_MMAP_THRESHOLD_=262144)

# alloc_shim (2026-11-18): alloc_env, the LD_PRELOAD setting of cluster/alloc_log.c for the MD peer's `env`
# prefix, built once per job into out_dir with the job's gcc; empty, and logged, when it does not build
alloc_shim() {
    alloc_env=()
    local so="${out_dir}/alloc_log.so"
    if [[ ! -f "${so}" ]] && ! gcc -O2 -shared -fPIC -o "${so}" "${repo_root}/cluster/alloc_log.c" \
            > "${out_dir}/alloc_log.build.txt" 2>&1; then
        log "cluster/alloc_log.c did not build (alloc_log.build.txt); the run goes without it"
        return 0
    fi
    alloc_env=("LD_PRELOAD=${so}")
}

# probe_start NAME / probe_stop (E3_PROBE=1, 2026-11-18): cluster/proc_probe.py in the background, which
# 90 s into the run records the MD processes' memory maps and, where perf may count a user's own
# processes, 30 s of their 4K-aliasing counts (RUN/proc/); it ends on its own after those 120 s
probe_start() {
    probe_pid=
    if [[ "${E3_PROBE:-0}" == 1 ]]; then
        python "${repo_root}/cluster/proc_probe.py" "${out_dir}/$1" --delay 90 --seconds 30 \
            > "${out_dir}/$1.probe.log" 2>&1 &
        probe_pid=$!
    fi
}
probe_stop() {
    if [[ -n "${probe_pid:-}" ]]; then
        wait "${probe_pid}" 2>/dev/null || true
        probe_pid=
    fi
}

# sized_launch (2026-11-19): what plain_sized's mpirun needs to start ranks on every node of this job, as
# mscouple's manager starts a segment that reaches satellite nodes (SlurmPool.launch, mscouple/elastic.py):
# a hostfile (cluster/sized_hosts.py: this node first, one slot short), the prefix of the mpirun in use
# when its remote daemon lives there, every remote daemon started over ssh from this node, the job step's
# variables out of mpirun's environment (they select Slurm's launcher, which reaches one part of a
# heterogeneous job at most), and the variables the remote ranks need forwarded. Sets sized_opts (mpirun
# options) and plain_prefix (run_plain's command prefix), and logs an ssh into each other node first, as
# the manager checks its first satellite. Returns 1, logged and with plain_sized.rc 1, when the job's
# nodes cannot be read or do not place the ranks.
sized_launch() {
    local line prefix name host listed delim answer forwarded=()
    if ! line="$(python "${repo_root}/cluster/sized_hosts.py" "${out_dir}" "${sized_ranks}" 2>&1)"; then
        log "plain_sized not run: ${line}"
        echo 1 > "${out_dir}/plain_sized.rc"
        return 1
    fi
    log "plain_sized: ${line}"
    sized_opts=(--hostfile "${out_dir}/hosts.plain_sized")
    prefix="$(dirname "$(dirname "$(readlink -f "$(command -v mpirun)")")")"
    if [[ -e "${prefix}/bin/prted" || -e "${prefix}/bin/orted" ]]; then
        sized_opts+=(--prefix "${prefix}")
    fi
    plain_prefix=(env)
    while IFS= read -r name; do
        plain_prefix+=(-u "${name}")
    done < <(compgen -e | grep -E '^(SLURM_|SLURMD_|PMI_|OMPI_MCA_plm|OMPI_MCA_ras|PMIX_)' | grep -v '^PMIX_MCA_' || true)
    plain_prefix+=(OMPI_MCA_plm_rsh_no_tree_spawn=1 PRTE_MCA_plm_ssh_no_tree_spawn=1)
    for name in PATH LD_LIBRARY_PATH PYTHONPATH OMP_NUM_THREADS CUDA_VISIBLE_DEVICES; do
        if [[ "$(declare -p "${name}" 2>/dev/null)" == "declare -x "* ]]; then
            forwarded+=("${name}")
        fi
    done
    if [[ -n "${OMPI_MCA_mca_base_env_list+set}" ]]; then
        # Open MPI aborts an mpirun that combines -x with this list: the names join the list instead
        delim="${OMPI_MCA_mca_base_env_list_delimiter:-;}"
        listed="${OMPI_MCA_mca_base_env_list}"
        for name in "${forwarded[@]}"; do
            case "${delim}${listed}${delim}" in
                *"${delim}${name}${delim}"*|*"${delim}${name}="*) ;;
                *) listed="${listed:+${listed}${delim}}${name}" ;;
            esac
        done
        plain_prefix+=("OMPI_MCA_mca_base_env_list=${listed}")
    else
        for name in "${forwarded[@]}"; do
            sized_opts+=(-x "${name}")
        done
    fi
    while read -r host _ <&3; do
        answer="$(ssh -o BatchMode=yes -o ConnectTimeout=15 -o LogLevel=INFO "${host}" "sh -c 'echo ok \$(ulimit -l)'" \
                  2>&1 < /dev/null | tail -1 || true)"
        if [[ "${answer}" == ok* ]]; then
            log "plain_sized: ssh to ${host} works; locked-memory limit there: ${answer#ok }"
        else
            log "plain_sized: ssh to ${host} did not answer (${answer:-no output}); the launch is tried all the same"
        fi
    done 3< <(tail -n +2 "${out_dir}/hosts.plain_sized")
}

# first_nodes_gate (E3_FIRST_NODES, 2026-11-23): a fault injection that steers the auto run's first growth onto
# the nodes named, to exercise the slow-host test and the replacement on nodes known to be slow. mscouple is not
# changed: out_dir/first_nodes/ gets two wrappers that the auto run's manager finds first in its PATH
# (mscouple_prefix, run_mscouple). `scontrol -o show node`, the pool's one view of the cluster's nodes
# (elastic.SlurmPool.scan), reports every node but the named ones as State=ALLOCATED, so the pool offers
# none of them, while the gate is open; every other scontrol call passes through unchanged. The gate closes
# at the first sbatch, the first satellite request, which the `sbatch` wrapper records before passing it on,
# or E3_FIRST_NODES_S seconds after the run's start (a named node that is not free then would hold the run at
# its start count; it then grows as it would have). The pool repeats its scan at most once a minute
# (IDLE_CACHE_S) and a replacement waits out a minute after the acquisition before it (the scheduler's
# spacing, Manager.replacement_ready), so the scan a replacement reads was made after the gate closed. Each
# restricted scan and the closing are logged in out_dir/first_nodes/gate.log. Sets mscouple_prefix.
first_nodes_gate() {
    local dir="${out_dir}/first_nodes" real_scontrol real_sbatch allowed now
    rm -rf "${dir}"
    mkdir -p "${dir}"
    real_scontrol="$(command -v scontrol)"
    real_sbatch="$(command -v sbatch)"
    allowed="$(tr ' ' '|' <<< "${first_nodes}")"
    now="$(date +%s)"
    echo "${now} opened for ${first_nodes}: until the first sbatch, at most ${first_nodes_s} s" > "${dir}/gate.log"
    cat > "${dir}/scontrol" <<EOF
#!/usr/bin/env bash
# E3_FIRST_NODES (cluster/e3.sh, first_nodes_gate): while the gate is open, the pool's node scan shows
# every node but ${first_nodes} as fully allocated; every other call goes to ${real_scontrol} unchanged
gate='${dir}'
if [[ \$# -eq 3 && "\$1" == -o && "\$2" == show && "\$3" == node && ! -e "\${gate}/closed" ]]; then
    now="\$(date +%s)"
    if (( now >= $(( now + first_nodes_s )) )); then
        echo "\${now} deadline" > "\${gate}/closed"
        echo "\${now} closed at the deadline" >> "\${gate}/gate.log"
    else
        out="\$('${real_scontrol}' "\$@")"
        rc=\$?
        printf '%s\n' "\${out}" | sed -E '/(^|[[:space:]])NodeName=(${allowed})([[:space:]]|\$)/! s/(^|[[:space:]])State=[^[:space:]]+/\1State=ALLOCATED/'
        echo "\${now} restricted" >> "\${gate}/gate.log"
        exit "\${rc}"
    fi
fi
exec '${real_scontrol}' "\$@"
EOF
    cat > "${dir}/sbatch" <<EOF
#!/usr/bin/env bash
# E3_FIRST_NODES (cluster/e3.sh, first_nodes_gate): the first satellite request closes the gate; every call goes
# to ${real_sbatch} unchanged
gate='${dir}'
if [[ ! -e "\${gate}/closed" ]]; then
    now="\$(date +%s)"
    echo "\${now} sbatch" > "\${gate}/closed"
    echo "\${now} closed at the first sbatch" >> "\${gate}/gate.log"
fi
exec '${real_sbatch}' "\$@"
EOF
    chmod +x "${dir}/scontrol" "${dir}/sbatch"
    mscouple_prefix=(env "PATH=${dir}:${PATH}")
    log "auto: first growth steered onto ${first_nodes} (E3_FIRST_NODES): until the first satellite request, at most ${first_nodes_s} s"
}

# first_nodes_free (E3_FIRST_NODES_WAIT, 2026-11-23): before the auto run, the job waits, holding its node, until
# one of the E3_FIRST_NODES nodes has free cores (sinfo: idle or mixed with idle CPUs), at most E3_FIRST_NODES_WAIT
# minutes, one Slurm call a minute; the run starts either way. Each look is logged in out_dir/first_nodes.wait.
# Slow nodes are often busy, and a job's queue wait makes their state at submission a poor guide (job 21797303
# was submitted while node0422 was fully allocated).
first_nodes_free() {
    local started deadline seen free
    started="$(date +%s)"
    deadline=$(( started + 60 * first_nodes_wait ))
    while :; do
        slurm_gap
        seen="$(sinfo -h -N -n "$(tr ' ' ',' <<< "${first_nodes}")" -o '%N %T %C' 2>/dev/null | sort -u | paste -sd ';' - || true)"
        echo "$(date +%s) ${seen:-no answer}" >> "${out_dir}/first_nodes.wait"
        free="$(tr ';' '\n' <<< "${seen}" | awk '{split($3, c, "/"); if (($2 == "idle" || $2 == "mixed") && c[2] > 0) print $1}' \
                | sort -u | paste -sd ',' - || true)"
        if [[ -n "${free}" ]]; then
            log "auto: ${free} free after $(( ($(date +%s) - started) / 60 )) min (E3_FIRST_NODES_WAIT)"
            return 0
        fi
        if (( $(date +%s) >= deadline )); then
            log "auto: none of ${first_nodes} free after ${first_nodes_wait} min (E3_FIRST_NODES_WAIT); the run starts all the same"
            return 0
        fi
    done
}

# variant_inputs NAME MONITOR CHUNKS: out_dir/inputs_NAME, a copy of the run's inputs (links kept) whose
# scripts carry the coupling fix's telemetry (MONITOR=1: monitor <peer>_monitor.jsonl window 20) and/or
# run their production in chunks of 20 exchanges as the driver does (CHUNKS=1: run C pre no in a LAMMPS
# loop, each chunk post yes so LAMMPS prints its timers), for the diagnostic runs of 2026-11-17
variant_inputs() {
    local dst="${out_dir}/inputs_$1"
    rm -rf "${dst}"
    mkdir -p "${dst}"
    cp -RP "${run_from}"/. "${dst}/"
    python - "${dst}" "$2" "$3" "${exchanges}" <<'PY'
import pathlib, re, sys
dst, monitor, chunks, exchanges = pathlib.Path(sys.argv[1]), sys.argv[2] == "1", sys.argv[3] == "1", int(sys.argv[4])
if exchanges % 20:
    sys.exit(f"e3.sh: {exchanges} exchanges are not whole chunks of 20")
for name, peer in (("in.md", "md"), ("in.dpd", "dpd")):
    path = dst / name
    text = path.read_text()
    if monitor:
        fixes = list(re.finditer(r"(?m)^fix\s+\S+\s+\S+\s+mui\b(?:[^\n]*&[ \t]*\n)*[^\n]*", text))
        if len(fixes) != 1:
            sys.exit(f"e3.sh: {name} has {len(fixes)} fix mui commands; expected one")
        end = fixes[0].end()
        text = text[:end].rstrip() + f" monitor {peer}_monitor.jsonl window 20" + text[end:]
    if chunks:
        runs = list(re.finditer(r"(?m)^[ \t]*run[ \t]+(\d+)[ \t]*$", text))
        if len(runs) != 1:
            sys.exit(f"e3.sh: {name} has {len(runs)} run lines; expected one")
        steps, n = int(runs[0].group(1)), exchanges // 20
        if steps % n:
            sys.exit(f"e3.sh: {name}: run {steps} is not {n} equal chunks")
        per = steps // n
        loop = (f"run {per} post yes\nvariable e3chunk loop {n - 1}\nlabel e3chunks\n"
                f"run {per} pre no post yes\nnext e3chunk\njump SELF e3chunks")
        text = text[:runs[0].start()] + loop + text[runs[0].end():]
    path.write_text(text)
PY
}

for run in ${runs}; do
    case "${run}" in auto|static) ;; *) probe_start "${run}" ;; esac
    case "${run}" in
        auto)
            # a run an earlier job finished is kept (run_mscouple); its snapshot and
            # satellite records belong to that job, so none is taken here
            fresh=1
            if [[ "$(cat "${out_dir}/auto.rc" 2>/dev/null)" == 0 ]] && run_finished "${out_dir}/auto"; then
                fresh=0
            fi
            if (( fresh )) && [[ -n "${SLURM_JOB_ID:-}" ]]; then
                # what the pool offers right before the run: whole idle nodes and spare cores
                slurm_gap
                python -m mscouple.allocation --fixed-ranks 1 > "${out_dir}/alloc_grow.json" || true
            fi
            if (( fresh )) && [[ -n "${first_nodes}" ]]; then
                if (( first_nodes_wait > 0 )); then
                    first_nodes_free
                fi
                first_nodes_gate
            fi
            run_mscouple auto "${bound}" "${mpi_opts[@]}" "${bindings[@]}" -np auto "${cpu_lmp}" "${peers[@]}"
            mscouple_prefix=()
            if (( fresh )) && [[ -n "${SLURM_JOB_ID:-}" ]]; then
                # a satellite the manager could not cancel (an sbatch that timed out after Slurm
                # made the job, a failed scancel) would hold its node through the static run
                slurm_gap
                scancel --user="${USER}" --name="mscouple-${SLURM_JOB_ID}" || true
            fi
            if (( fresh )); then
                satellite_record auto "${e3_start}"
            fi ;;
        static)
            # one segment: a stop past the run's end, no controller, no pool
            run_mscouple static "${bound}" --no-grow --boundaries "$(( 2 * exchanges ))" \
                "${mpi_opts[@]}" "${bindings[@]}" -np "${static_ranks}" "${cpu_lmp}" "${peers[@]}" ;;
        plain)
            # the static run's mpirun line without the drivers: the GPU peer first, each
            # peer's log named as the manager names it
            run_plain plain "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${cpu_lmp}" -log md.log -in in.md ;;
        plain_sized)
            # the ordinary launch sized from the start (2026-11-19): plain's line at E3_SIZED md ranks
            # over every node of this job, started as sized_launch (above) sets it up
            if sized_launch; then
                run_plain plain_sized "${sized_bound}" "${sized_opts[@]}" "${mpi_opts[@]}" "${bindings[@]}" \
                    -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                    : -np "${sized_ranks}" "${cpu_lmp}" -log md.log -in in.md
            fi
            plain_prefix=() ;;
        plain_heap)
            # diagnostic (2026-11-16): plain with glibc's mmap threshold at its 32 MiB maximum, so that
            # LAMMPS's arrays come from the heap, which transparent huge pages can back, and not from
            # mappings of their own
            run_plain plain_heap "${bound}" "${mpi_opts[@]}" "${bindings[@]}" -x MALLOC_MMAP_THRESHOLD_=33554432 \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${cpu_lmp}" -log md.log -in in.md ;;
        plain_core63)
            # diagnostic (2026-11-17): plain with the manager's stand-in on CPU 63
            core63_start
            run_plain plain_core63 "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${cpu_lmp}" -log md.log -in in.md
            core63_stop ;;
        driver|driver_core63)
            # diagnostics (2026-11-17): mscouple's drivers under mpirun alone, without the manager (no
            # control file, so the scripts run to their end), with or without the stand-in on CPU 63;
            # LAMMPS's logs in the run's directory, the drivers' records in seg00/. From job J on (after
            # 20905470) the MD driver runs through cluster/layout_probe.py, which records the array placement
            # after the script
            [[ "${run}" != driver_core63 ]] || core63_start
            run_plain "${run}" "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 python "${repo_root}/mscouple/driver.py" --peer dpd --run-dir "${out_dir}/${run}" --segment 0 \
                --window 20 --lib "$(dirname "${gpu_lmp}")/liblammps.so.0" -- -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" python "${repo_root}/cluster/layout_probe.py" --layout layout.jsonl \
                -- --peer md --run-dir "${out_dir}/${run}" \
                --segment 0 --window 20 --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md
            core63_stop ;;
        driver_md)
            # diagnostic (2026-11-17): the driver for the MD peer only; the GPU peer as plain launches it
            run_plain "${run}" "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" python "${repo_root}/cluster/layout_probe.py" --layout layout.jsonl \
                -- --peer md --run-dir "${out_dir}/${run}" \
                --segment 0 --window 20 --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        lib_import|lib_lines)
            # diagnostics (2026-11-17): lib with the driver module imported first, or with the script
            # issued line by line as the driver replays it (cluster/lib_md.py)
            case "${run}" in
                lib_import) lib_variant=(--import-driver) ;;
                lib_lines)  lib_variant=(--lines) ;;
            esac
            run_plain "${run}" "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" python "${repo_root}/cluster/lib_md.py" "${lib_variant[@]}" --layout layout.jsonl \
                --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        plain_monitor|plain_chunks|plain_chunks_monitor)
            # diagnostics (2026-11-17): plain's line on input variants with the fix's telemetry, with
            # the production in chunks of 20 exchanges, or both (variant_inputs above)
            case "${run}" in
                plain_monitor)        variant_inputs "${run}" 1 0 ;;
                plain_chunks)         variant_inputs "${run}" 0 1 ;;
                plain_chunks_monitor) variant_inputs "${run}" 1 1 ;;
            esac
            saved_from="${run_from}"
            run_from="${out_dir}/inputs_${run}"
            run_plain "${run}" "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${cpu_lmp}" -log md.log -in in.md
            run_from="${saved_from}" ;;
        lib)
            # diagnostic (2026-11-16): plain, with the MD peer run by LAMMPS's Python module in one
            # file call (cluster/lib_md.py), no driver: the library path without chunks or telemetry;
            # from job J on (after 20905470) each rank records its array placement after the script (--layout)
            run_plain lib "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" python "${repo_root}/cluster/lib_md.py" --layout layout.jsonl \
                --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        lib_both)
            # diagnostic (2026-11-16): as lib, the GPU peer through the module too
            run_plain lib_both "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 python "${repo_root}/cluster/lib_md.py" --lib "$(dirname "${gpu_lmp}")/liblammps.so.0" \
                -- -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" python "${repo_root}/cluster/lib_md.py" \
                --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        plain_alloc)
            # diagnostic (2026-11-18): plain with cluster/alloc_log.c preloaded into the MD peer, which
            # records where the lmp executable's per-atom arrays lie (alloc.<pid>.txt)
            alloc_shim
            run_plain plain_alloc "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" env ${alloc_env[@]+"${alloc_env[@]}"} "${cpu_lmp}" -log md.log -in in.md ;;
        plain_mmap)
            # diagnostic (2026-11-18): plain with the MD peer's mmap threshold fixed (mmap_env above), and
            # alloc_log.c preloaded as in plain_alloc to show where the arrays then lie
            alloc_shim
            run_plain plain_mmap "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${mmap_env[@]}" ${alloc_env[@]+"${alloc_env[@]}"} "${cpu_lmp}" -log md.log -in in.md ;;
        lib_mmap)
            # diagnostic (2026-11-18): lib so, its ranks recording where the arrays then lie
            run_plain lib_mmap "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 "${gpu_lmp}" -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${mmap_env[@]}" python "${repo_root}/cluster/lib_md.py" --layout layout.jsonl \
                --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        driver_mmap)
            # diagnostic (2026-11-18): driver so (both peers under the driver, the MD peer through
            # layout_probe.py as in the driver run, only its mmap threshold fixed)
            run_plain driver_mmap "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np 1 python "${repo_root}/mscouple/driver.py" --peer dpd --run-dir "${out_dir}/${run}" --segment 0 \
                --window 20 --lib "$(dirname "${gpu_lmp}")/liblammps.so.0" -- -log dpd.log "${gpu_opts[@]}" -in in.dpd \
                : -np "${static_ranks}" "${mmap_env[@]}" python "${repo_root}/cluster/layout_probe.py" --layout layout.jsonl \
                -- --peer md --run-dir "${out_dir}/${run}" \
                --segment 0 --window 20 --lib "$(dirname "${cpu_lmp}")/liblammps.so.0" -- -log md.log -in in.md ;;
        *)
            log "unknown run '${run}' in E3_RUNS" ;;
    esac
    probe_stop
done

lib_stop_sampler
python cluster/e3_report.py "${out_dir}" | tee "${out_dir}/report.txt"
