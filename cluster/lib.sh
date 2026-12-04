# shellcheck shell=bash
# Parts of the cluster measurement script e0.sh that later scripts can share:
# the two executables, the provenance record and its keeping across a
# resubmission, Slurm call spacing, a node-load sampler, the md rank ceiling,
# one static mscouple run with its own wall bound, and one run under mpirun
# alone (run_plain). size.sh predates this
# file and keeps its own copy of these parts, as it ran for the sizing jobs
# 17180458 and 17166672.
#
# Source it from a script in cluster/ and call lib_init OUT_DIR TAG first. It
# sets repo_root, out_dir, cpu_lmp, gpu_lmp, n_gpus, gpu_opts, mpi_opts and
# run_from (the directory runs start in, whose input scripts they read: the
# package example unless the caller sets another);
# lib_keep_earlier sets earlier_dir (lib_restore_earlier undoes it), lib_ceiling
# sets ceiling and start.

# lib_init OUT_DIR TAG: paths, executables and the GPUs this job may use
lib_init() {
    out_dir="$1"
    lib_tag="$2"
    repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    cd "${repo_root}"
    mkdir -p "${out_dir}"
    out_dir="$(cd "${out_dir}" && pwd)"
    export PYTHONPATH="${repo_root}${PYTHONPATH:+:${PYTHONPATH}}"
    export OMP_NUM_THREADS=1
    last_slurm=0
    load_pid=

    # the CPU build, and the Kokkos build for this GPU
    cpu_lmp="${repo_root}/lammps/build/lmp"
    local arch
    case "$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1 | tr -d ' ' || true)" in
        6.0) arch=pascal60 ;;   6.1) arch=pascal61 ;;
        7.0) arch=volta70 ;;   7.5) arch=turing75 ;;
        8.0) arch=ampere80 ;;  8.6) arch=ampere86 ;;
        8.9) arch=ada89 ;;     9.0) arch=hopper90 ;;
        *)   arch=none ;;
    esac
    gpu_lmp="${repo_root}/lammps/build_kk_${arch}/lmp"
    local exe
    for exe in "${cpu_lmp}" "${gpu_lmp}"; do
        [[ -x "${exe}" ]] || { log "missing executable ${exe}: build first (cluster/job_build.slurm)"; exit 1; }
    done
    # GPUs this job may use: Slurm names them in CUDA_VISIBLE_DEVICES
    if [[ -n "${CUDA_VISIBLE_DEVICES:-}" ]]; then
        local visible
        IFS=, read -r -a visible <<< "${CUDA_VISIBLE_DEVICES}"
        n_gpus="${#visible[@]}"
    else
        n_gpus="$(nvidia-smi --list-gpus 2>/dev/null | wc -l)"
    fi
    gpu_opts=(-k on g 1 t 1 -sf kk -pk kokkos newton on neigh half)
    mpi_opts=(--bind-to core --map-by slot)
    run_from="${repo_root}/mscouple/examples/couette"
}

log() { echo "[${lib_tag} $(date +%H:%M:%S)] $*" | tee -a "${out_dir}/${lib_tag}.log"; }

# Slurm calls at least 60 s apart in a job, as Palmetto asks of repeated Slurm
# calls: lib.sh's scontrol and squeue, and a run's own. A static mscouple run
# calls squeue at its start, at each boundary and, after its last boundary,
# once a minute until it exits, so run_mscouple counts its exit as a call.
slurm_gap() {
    if [[ -n "${SLURM_JOB_ID:-}" ]]; then
        local wait=$(( last_slurm + 60 - $(date +%s) ))
        (( wait <= 0 )) || sleep "${wait}"
    fi
    last_slurm="$(date +%s)"
}

# lib_provenance FILE...: env.txt (as check.sh and size.sh record it, plus the
# job's cpuset), the checksums of the named files, git_diff.txt and, in a job,
# the Slurm environment and scontrol's view of the job
lib_provenance() {
    {
        echo "date:    $(date -Is)"
        echo "host:    $(hostname)"
        echo "job:     ${SLURM_JOB_ID:-none}${SLURM_ARRAY_JOB_ID:+ (array ${SLURM_ARRAY_JOB_ID} task ${SLURM_ARRAY_TASK_ID:-?})}"
        echo "repo:    ${repo_root}"
        echo "git:     $(git -C "${repo_root}" rev-parse HEAD 2>/dev/null || echo none)"
        echo "dirty:   $(git -C "${repo_root}" status --porcelain --untracked-files=no 2>/dev/null | wc -l) tracked files modified"
        echo "python:  $(command -v python) $(python --version 2>&1)"
        echo "mpirun:  $(command -v mpirun)"
        mpirun --version 2>&1 | head -1
        echo "cpu lmp: ${cpu_lmp}"
        echo "gpu lmp: ${gpu_lmp}"
        local exe
        for exe in "${cpu_lmp}" "${gpu_lmp}"; do
            echo "flags:   $(dirname "${exe}") $(grep -h '^CMAKE_CXX_FLAGS_RELEASE:' "$(dirname "${exe}")/CMakeCache.txt" 2>/dev/null)"
        done
        echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-unset}"
        grep -h '^Cpus_allowed_list' /proc/self/status
        nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader
        nvidia-smi --query-gpu=index,pci.bus_id --format=csv,noheader
        nvidia-smi topo -m
        lscpu | grep -E '^(Model name|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|CPU\(s\)|NUMA node)'
        echo "thp:     $(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null); defrag $(cat /sys/kernel/mm/transparent_hugepage/defrag 2>/dev/null)"
        echo "glibc:   $(ldd --version 2>/dev/null | head -1)"
        # the library each process type binds liblammps's libm calls to (the 2.9% pair-time gap
        # between plain and static, REALLOCATION.md Status 2026-11-16): the executable, and the
        # library opened in this Python as the driver opens it
        echo "bindings, lmp:"
        LD_BIND_NOW=1 LD_DEBUG=bindings timeout 60 "${cpu_lmp}" -h 2>&1 >/dev/null \
            | grep -E "liblammps[^ ]* .*normal symbol \`(log|exp|sqrt|pow|erfc)'" | sed -E 's/^ *[0-9]+: *//' | sort -u
        echo "bindings, python:"
        LD_BIND_NOW=1 LD_DEBUG=bindings timeout 60 python -c "import ctypes, mpi4py; mpi4py.rc.initialize = False; from mpi4py import MPI; import lammps; ctypes.CDLL('$(dirname "${cpu_lmp}")/liblammps.so.0', ctypes.RTLD_GLOBAL)" 2>&1 >/dev/null \
            | grep -E "liblammps[^ ]* .*normal symbol \`(log|exp|sqrt|pow|erfc)'" | sed -E 's/^ *[0-9]+: *//' | sort -u
        python -c "import lammps, mpi4py; mpi4py.rc.initialize = False; mpi4py.rc.finalize = False; from mpi4py import MPI; print('lammps module:', lammps.__file__); print('mpi4py:', MPI.Get_library_version().splitlines()[0])"
        # what a launch across nodes can use: the MPI's transports and launchers, the
        # locked-memory limit InfiniBand needs, and the site's MPI settings in the environment
        echo "transports:"
        ompi_info 2>/dev/null | grep -E 'MCA (pml|btl|mtl|plm|ras):' | sed 's/^ */  /'
        prte_info 2>/dev/null | grep -E 'MCA (plm|ras):' | sed 's/^ */  /'     # Open MPI 5's launchers
        ucx_info -v 2>/dev/null | head -2 | sed 's/^/  /'
        echo "ulimit -l: $(ulimit -l)"
        env | grep -E '^(OMPI|PMIX|PRTE|UCX)_' | sort
    } > "${out_dir}/env.txt" 2>&1 || true
    # A desktop test on a build without host optimization is a test of the scripts only.
    if ! grep -q -- '-O[1-3s]' <(grep -h '^CMAKE_CXX_FLAGS_RELEASE:' "$(dirname "${gpu_lmp}")/CMakeCache.txt" 2>/dev/null); then
        log "warning: $(dirname "${gpu_lmp}") has no -O in CMAKE_CXX_FLAGS_RELEASE (host code -O0): its GPU-peer timings are not representative"
    fi
    ( cd "${repo_root}" && md5sum "$@" ) > "${out_dir}/code_md5.txt" 2>&1 || true
    git -C "${repo_root}" diff > "${out_dir}/git_diff.txt" 2>/dev/null || true
    if [[ -n "${SLURM_JOB_ID:-}" ]]; then
        env | grep '^SLURM_' | sort > "${out_dir}/slurm_env.txt"
        slurm_gap
        scontrol show job -d "${SLURM_JOB_ID}" > "${out_dir}/scontrol.txt" 2>&1 || true
    fi
}

# lib_cuda_probe [TRACE]: whether a process on this node can start CUDA, layer
# by layer. nvidia-smi listing the GPUs does not say: on node0005 (E4 job
# 22095741, two P100s) it listed both, and every launch then failed in
# Kokkos's first CUDA call (cudaGetDeviceCount: unknown error); a second P100
# node, node0039 (job 22098545), failed a test of this probe and both its
# runs. The record: the GPUs' modes and the processes on them; the device
# files, the kernel's device numbers and modules (CUDA needs nvidia-uvm, which
# nvidia-smi does not), the driver's processes this user can see and what the
# kernel log says of the driver; then four tests, each its own process bounded
# at two minutes, whose result lines start with the test's name and give
# CUDA's return code (0 is success): driver (the driver library alone: cuInit,
# then a context on each visible device), no modules (cuInit again in an empty
# environment with the system's python: the node without this job's modules),
# runtime (the toolkit runtime the Kokkos build links: cudaGetDeviceCount) and
# after MPI_Init (the driver library in a process MPI has initialized, as
# every rank is). When the driver test fails, the same start runs once more
# under strace: the driver's files and devices and the calls on them that
# failed, the whole trace kept in TRACE if given. Prints the record and
# returns 1 when a test failed; after lib_init.
# lib_cuda_probe_results FILE puts a record's result lines on one line.
lib_cuda_probe() {
    local status=0 driver=0 cudart kernel_log trace system_python clean
    echo "## $(hostname -s): kernel $(uname -r), up since $(uptime -s 2>/dev/null || echo unknown)"
    echo "## GPUs: index, name, compute mode, persistence mode, memory used, memory total"
    nvidia-smi --query-gpu=index,name,compute_mode,persistence_mode,memory.used,memory.total \
        --format=csv,noheader 2>&1 || true
    echo "## compute processes on them: GPU, pid, memory"
    nvidia-smi --query-compute-apps=gpu_uuid,pid,used_memory --format=csv,noheader 2>&1 || true
    echo "## device files"
    ls -l /dev/nvidia* 2>&1 || true
    echo "## the kernel's device numbers (a device file with another major number is stale)"
    grep -i nvidia /proc/devices 2>&1 || true
    echo "## kernel modules: name, users"
    awk '$1 ~ /^nvidia/ {print $1, $3}' /proc/modules 2>&1 || true
    cat /proc/driver/nvidia/version 2>&1 || true
    echo "## nvidia-modprobe, which the driver library runs to load nvidia-uvm and make its device file"
    ls -l "$(command -v nvidia-modprobe 2>/dev/null || echo /usr/bin/nvidia-modprobe)" 2>&1 || true
    echo "## the kernel log on the driver (often closed to users)"
    if kernel_log="$(dmesg 2>&1)"; then
        grep -i -E 'nvrm|nvidia|uvm|xid' <<< "${kernel_log}" | tail -n 20 | grep . \
            || echo "readable; no line names the driver"
    else
        echo "not readable: $(tail -n 1 <<< "${kernel_log}")"
    fi
    echo "## CUDA_* in the environment, and an MPS pipe directory if there is one"
    env | grep -E '^CUDA_' || true
    ls -ld "${CUDA_MPS_PIPE_DIRECTORY:-/tmp/nvidia-mps}" 2>/dev/null || true
    echo "## processes of the driver's daemons and of CUDA that this user can see: user, pid, age, command"
    ps -eo user:12,pid,etime,args 2>/dev/null \
        | awk '$4 !~ /^\[/ && tolower($0) ~ /nvidia|cuda|mps|xorg|dcgm|hostengine/ && $0 !~ /awk|ps -eo/' \
        | cut -c1-160 | head -n 12 || true
    echo "## driver: the driver library alone: cuInit, then a context on each visible device"
    lib_cuda_test driver python - <<'PY' || driver=1
import ctypes, os, sys
try:
    cu = ctypes.CDLL("libcuda.so.1")
except OSError as error:
    sys.exit(f"driver: libcuda.so.1 does not load: {error}")
with open("/proc/self/maps") as maps:
    path = next((line.split()[-1] for line in maps if "libcuda.so" in line), "unknown")
print(f"loaded {path} ({os.path.basename(os.path.realpath(path))})", flush=True)

def named(rc):
    text = ctypes.c_char_p()
    if hasattr(cu, "cuGetErrorName"):
        cu.cuGetErrorName(rc, ctypes.byref(text))
    return f"{rc} ({text.value.decode()})" if text.value else str(rc)

rc = cu.cuInit(0)
print(f"driver: cuInit -> {named(rc)}", flush=True)
if rc:
    sys.exit(1)
count = ctypes.c_int(0)
rc = cu.cuDeviceGetCount(ctypes.byref(count))
print(f"driver: cuDeviceGetCount -> {named(rc)}: {count.value} device(s)", flush=True)
bad = rc != 0
create, destroy = getattr(cu, "cuCtxCreate_v2", None), getattr(cu, "cuCtxDestroy_v2", None)
for k in range(count.value if rc == 0 and create and destroy else 0):
    device, name, context = ctypes.c_int(0), ctypes.create_string_buffer(128), ctypes.c_void_p()
    cu.cuDeviceGet(ctypes.byref(device), k)
    cu.cuDeviceGetName(name, len(name), device)
    rc = create(ctypes.byref(context), 0, device)
    print(f"driver: device {k} ({name.value.decode(errors='replace')}): cuCtxCreate -> {named(rc)}", flush=True)
    if rc == 0:
        destroy(context)
    bad = bad or rc != 0
sys.exit(1 if bad else 0)
PY
    if (( driver )); then
        status=1
        if command -v strace > /dev/null 2>&1; then
            echo "## that start again under strace: the driver's files and devices, and the calls on them that failed"
            trace="${1:-$(mktemp)}"
            timeout 120 strace -f -y -e trace=%file,ioctl -o "${trace}" \
                python -c 'import ctypes; ctypes.CDLL("libcuda.so.1").cuInit(0)' > /dev/null 2>&1 || true
            awk '/ioctl\(/ { if ($0 ~ /nvidia/ && $0 ~ / = -1 /) print; next }
                 /\+\+\+ (exited|killed)/ { print; next }
                 /nvidia|modprobe/ && !(/ENOENT/ && /\.so/) && !/application-profile/' "${trace}" 2>&1 \
                | sed -E 's/AT_FDCWD<[^>]*>/AT_FDCWD/' | tail -n 60 || true
            echo "## ioctl calls per device in that start"
            grep -a -o 'ioctl([0-9]*<[^>]*nvidia[^>]*>' "${trace}" 2> /dev/null | sed -E 's/^[^<]*<//; s/>$//' \
                | sort | uniq -c || true
            [[ -n "${1:-}" ]] || rm -f "${trace}"
        else
            echo "## strace is not on this node: no trace of the failed start"
        fi
    fi
    echo "## no modules: cuInit in an empty environment with the system's python (the node without this job's modules)"
    clean=(env -i)
    [[ -z "${CUDA_VISIBLE_DEVICES+set}" ]] || clean+=("CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES}")
    system_python=/usr/bin/python3
    [[ -x "${system_python}" ]] || system_python=/usr/libexec/platform-python
    lib_cuda_test "no modules" "${clean[@]}" "${system_python}" - <<'PY' || status=1
import ctypes, sys
try:
    cu = ctypes.CDLL("libcuda.so.1")
except OSError as error:
    sys.exit(f"no modules: libcuda.so.1 does not load: {error}")
rc = cu.cuInit(0)
print(f"no modules: cuInit -> {rc}", flush=True)
sys.exit(1 if rc else 0)
PY
    cudart="$(ldd "$(dirname "${gpu_lmp}")/liblammps.so" 2>/dev/null | awk '/libcudart/ && !seen++ {print $3}' || true)"
    [[ -f "${cudart}" ]] || cudart=libcudart.so
    echo "## runtime: the toolkit runtime of the Kokkos build (${cudart}): cudaGetDeviceCount, Kokkos's first CUDA call"
    lib_cuda_test runtime python - "${cudart}" <<'PY' || status=1
import ctypes, sys
try:
    runtime = ctypes.CDLL(sys.argv[1])
except OSError as error:
    sys.exit(f"runtime: {sys.argv[1]} does not load: {error}")
runtime.cudaGetErrorString.restype = ctypes.c_char_p
count = ctypes.c_int(0)
rc = runtime.cudaGetDeviceCount(ctypes.byref(count))
print(f"runtime: cudaGetDeviceCount -> {rc} ({runtime.cudaGetErrorString(rc).decode()}): "
      f"{count.value} device(s)", flush=True)
sys.exit(1 if rc else 0)
PY
    echo "## after MPI_Init: the driver library in a process MPI has initialized, as every rank is: cuInit"
    lib_cuda_test "after MPI_Init" mpirun -np 1 python -c 'from mpi4py import MPI
import ctypes, sys
rc = ctypes.CDLL("libcuda.so.1").cuInit(0)
print(f"after MPI_Init: cuInit -> {rc}", flush=True)
sys.exit(1 if rc else 0)' || status=1
    return "${status}"
}

# lib_cuda_test NAME COMMAND...: one test of lib_cuda_probe, bounded at two
# minutes, its script on standard input if it has one. Prints the test's output;
# a test that fails without a result line of its own (a timeout, a crash, a
# launcher that could not start it) gets one, so that every failure is named.
lib_cuda_test() {
    local name="$1" out rc=0
    shift
    out="$(timeout 120 "$@" 2>&1)" || rc=$?
    [[ -z "${out}" ]] || echo "${out}"
    (( rc )) || return 0
    grep -q "^${name}: " <<< "${out}" \
        || echo "${name}: no result, exit ${rc}$( (( rc != 124 )) || echo ' (timed out)')"
    return 1
}

# lib_cuda_probe_results FILE: the tests' result lines of the record
# lib_cuda_probe wrote into FILE, on one line (for a log)
lib_cuda_probe_results() {
    grep -a -E '^(driver|no modules|runtime|after MPI_Init): ' "$1" 2> /dev/null | paste -sd ';' - | sed 's/;/; /g' || true
}

# lib_keep_earlier FILE...: the named files an earlier job wrote into out_dir
# (its provenance, settings and report) move to out_dir/earlier<k>/, k counting
# up, so a resubmission into the same directory keeps the record of the runs
# it keeps. Sets earlier_dir to that directory, or to nothing.
lib_keep_earlier() {
    earlier_dir=
    local f found=() k=1
    for f in "$@"; do
        if [[ -e "${out_dir}/${f}" ]]; then
            found+=("${f}")
        fi
    done
    (( ${#found[@]} )) || return 0
    while [[ -e "${out_dir}/earlier${k}" ]]; do k=$(( k + 1 )); done
    earlier_dir="${out_dir}/earlier${k}"
    mkdir -p "${earlier_dir}"
    for f in "${found[@]}"; do
        mv "${out_dir}/${f}" "${earlier_dir}/"
    done
    log "an earlier job's ${found[*]} moved to earlier${k}/"
}

# lib_restore_earlier FILE...: undoes lib_keep_earlier for a job that stops
# before it runs anything: this job's files of these names move to
# out_dir/refused<k>/ and the earlier job's move back, so the next
# resubmission is compared with the job whose runs it keeps.
lib_restore_earlier() {
    local f k=1
    while [[ -e "${out_dir}/refused${k}" ]]; do k=$(( k + 1 )); done
    mkdir -p "${out_dir}/refused${k}"
    for f in "$@"; do
        if [[ -e "${out_dir}/${f}" ]]; then
            mv "${out_dir}/${f}" "${out_dir}/refused${k}/"
        fi
        if [[ -n "${earlier_dir}" && -e "${earlier_dir}/${f}" ]]; then
            mv "${earlier_dir}/${f}" "${out_dir}/"
        fi
    done
    if [[ -n "${earlier_dir}" ]]; then
        rmdir "${earlier_dir}" 2>/dev/null || true
    fi
    log "this job's files moved to refused${k}/ and the earlier job's back"
}

# lib_guard_settings "PATTERN..." FILE...: once this job has written settings.json, refuse
# (exit 1; this job's FILEs move to refused<k>/ and the earlier job's back) when it
# differs from the newest settings.json an earlier job left in earlier<k>/ (one that
# died before writing its own has none), or when runs matching a PATTERN (globs in
# out_dir, space-separated) exist with no earlier settings.json to say how they ran.
# A resubmission thereby keeps finished runs only when they ran the same sweep.
lib_guard_settings() {
    local patterns="$1" reference= refuse= k pattern
    shift
    for (( k = 1; ; k++ )); do
        [[ -d "${out_dir}/earlier${k}" ]] || break
        if [[ -e "${out_dir}/earlier${k}/settings.json" ]]; then
            reference="${out_dir}/earlier${k}/settings.json"
        fi
    done
    if [[ -n "${reference}" ]]; then
        python -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])) == json.load(open(sys.argv[2])) else 1)' \
            "${reference}" "${out_dir}/settings.json" || refuse="settings.json differs from the earlier job's (${reference})"
    else
        for pattern in ${patterns}; do
            if compgen -G "${out_dir}/${pattern}" > /dev/null; then
                refuse="runs exist but no earlier settings.json says how they ran"
            fi
        done
    fi
    if [[ -n "${refuse}" ]]; then
        log "${refuse}: nothing run; resubmit with the same settings, or into a new directory"
        lib_restore_earlier "$@"
        exit 1
    fi
}

# lib_load_sampler: every 30 s, one line of node_load.jsonl with the node's
# load average and how busy the cores inside and outside this job's cpuset
# were since the last line (from /proc, no Slurm call): the cores outside are
# other jobs on a shared node. Since 2026-11-16 also the mean clock of the
# cores inside and the node's anonymous huge pages. Stopped by lib_stop_sampler.
lib_load_sampler() {
    [[ -r /proc/stat ]] || return 0
    python - "${out_dir}/node_load.jsonl" <<'PY' &
import json, os, sys, time

def allowed():
    return {int(c) for c in os.sched_getaffinity(0)}

def meminfo_kb(key):
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith(key + ":"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None

def mean_mhz(cpus):
    # the cores' current clock as /proc/cpuinfo reports it, averaged over this job's cpuset
    values, cpu = [], None
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("processor"):
                    cpu = int(line.split(":")[1])
                elif line.startswith("cpu MHz") and cpu in cpus:
                    values.append(float(line.split(":")[1]))
    except (OSError, ValueError):
        pass
    return round(sum(values) / len(values), 1) if values else None

def ticks():
    out = {}
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu") and line[3].isdigit():
                parts = line.split()
                values = [int(v) for v in parts[1:]]
                idle = values[3] + (values[4] if len(values) > 4 else 0)
                out[int(parts[0][3:])] = (sum(values), idle)
    return out

mine, before = allowed(), ticks()
with open(sys.argv[1], "a") as log:
    while True:
        time.sleep(30)
        now = ticks()
        busy = {"inside": 0.0, "outside": 0.0}
        for cpu, (total, idle) in now.items():
            t0, i0 = before.get(cpu, (total, idle))
            dt = total - t0
            if dt > 0:
                busy["inside" if cpu in mine else "outside"] += 1.0 - (idle - i0) / dt
        before = now
        load = os.getloadavg()
        log.write(json.dumps({"t": round(time.time(), 1), "load1": load[0],
                              "busy_inside": round(busy["inside"], 2),
                              "busy_outside": round(busy["outside"], 2),
                              "cores_inside": len(mine), "cores_outside": len(now) - len(mine),
                              "mhz_inside": mean_mhz(mine), "anon_huge_kb": meminfo_kb("AnonHugePages")}) + "\n")
        log.flush()
PY
    load_pid=$!
}

lib_stop_sampler() {
    if [[ -n "${load_pid:-}" ]]; then
        kill "${load_pid}" 2>/dev/null || true
        wait "${load_pid}" 2>/dev/null || true
        load_pid=
    fi
}

# lib_ceiling: the md rank ceiling and derived start mscouple would use here
lib_ceiling() {
    slurm_gap
    python -m mscouple.allocation --fixed-ranks 1 --no-grow > "${out_dir}/alloc_nogrow.json"
    read -r ceiling start < <(python -c "import json, sys; a = json.load(open(sys.argv[1])); print(a['ceiling'], a['start'])" \
                              "${out_dir}/alloc_nogrow.json")
}

# run_finished DIR: the manager marked the run in DIR finished
run_finished() {
    python -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("state") == "finished" else 1)' \
        "$1/run.json" 2>/dev/null
}

# set_aside NAME: an earlier attempt's directory and files move to NAME.partial<k>
set_aside() {
    local name="$1" k=1
    while [[ -e "${out_dir}/${name}.partial${k}" ]]; do k=$(( k + 1 )); done
    mv "${out_dir}/${name}" "${out_dir}/${name}.partial${k}"
    [[ ! -e "${out_dir}/${name}.out" ]] || mv "${out_dir}/${name}.out" "${out_dir}/${name}.partial${k}.out"
    rm -f "${out_dir}/${name}.rc"
    log "${name}: an unfinished earlier attempt moved to ${name}.partial${k}"
}

# run_mscouple NAME BOUND ARGS...: python -m mscouple --run-dir OUT/NAME ARGS...
# from run_from, ended after BOUND seconds; mscouple_prefix, when the caller sets it (e3.sh's
# E3_FIRST_NODES), is a command prefix of python, an `env` that changes its environment. A run an
# earlier job with the same OUT finished is kept; an unfinished one is moved
# aside and run again from its start. A finished run's restart files are
# removed: only a continuation reads them.
run_mscouple() {
    local name="$1" bound="$2"
    shift 2
    if [[ "$(cat "${out_dir}/${name}.rc" 2>/dev/null)" == 0 ]] && run_finished "${out_dir}/${name}"; then
        log "${name}: finished in an earlier job; kept"
        return 0
    fi
    [[ ! -e "${out_dir}/${name}" ]] || set_aside "${name}"
    slurm_gap
    local rc=0
    ( cd "${run_from}" &&
      timeout --kill-after=120 "${bound}" ${mscouple_prefix[@]+"${mscouple_prefix[@]}"} \
          python -m mscouple --run-dir "${out_dir}/${name}" "$@" ) \
        > "${out_dir}/${name}.out" 2>&1 || rc=$?
    last_slurm="$(date +%s)"     # the run may have called squeue until it exited
    echo "${rc}" > "${out_dir}/${name}.rc"
    if (( rc == 0 )) && run_finished "${out_dir}/${name}"; then
        find "${out_dir}/${name}" -name '*.restart' -type f -delete
    fi
    log "${name} rc ${rc}$( (( rc != 124 )) || echo ": ended at its bound")"
}

# run_plain NAME BOUND MPIRUN_ARGS...: mpirun MPIRUN_ARGS... in OUT/NAME, ended after BOUND
# seconds: coupled scripts without mscouple. OUT/NAME gets a copy of run_from's files (its links
# stay links), so the scripts read their data and write their logs and outputs there; mpirun's
# output goes to coupling.log. run.json records the command, the exit code and the wall time from
# mpirun's start to its exit, with state finished when mpirun exited 0 and every log the command
# names ends with LAMMPS's total wall time. Kept and set aside as run_mscouple's runs are.
# plain_prefix, when the caller sets it (e3.sh's plain_sized), is a command prefix of mpirun, an `env`
# that takes variables out of its environment or adds some; run.json records it.
run_plain() {
    local name="$1" bound="$2"
    shift 2
    local dir="${out_dir}/${name}" rc=0 t_launch t_exit
    if [[ "$(cat "${out_dir}/${name}.rc" 2>/dev/null)" == 0 ]] && run_finished "${dir}"; then
        log "${name}: finished in an earlier job; kept"
        return 0
    fi
    [[ ! -e "${dir}" ]] || set_aside "${name}"
    mkdir -p "${dir}"
    cp -RP "${run_from}"/* "${dir}/"
    t_launch="$(date +%s.%N)"
    ( cd "${dir}" && timeout --kill-after=120 "${bound}" ${plain_prefix[@]+"${plain_prefix[@]}"} mpirun "$@" ) \
        > "${dir}/coupling.log" 2>&1 || rc=$?
    t_exit="$(date +%s.%N)"
    echo "${rc}" > "${out_dir}/${name}.rc"
    PLAIN_PREFIX="${plain_prefix[*]-}" python - "${dir}" "${rc}" "${t_launch}" "${t_exit}" mpirun "$@" <<'PY'
import json, os, pathlib, sys
run, rc, t0, t1, cmd = pathlib.Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5:]
logs = [cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i] in ("-log", "-l")]
def complete(name):
    try:
        return "Total wall time:" in (run / name).read_text(errors="replace")
    except OSError:
        return False
reason = (None if rc == 0 else "ended at its bound" if rc == 124 else f"mpirun exited {rc}")
if reason is None and not logs:
    reason = "the command names no log"
if reason is None:
    reason = next((f"{name} has no total wall time" for name in logs if not complete(name)), None)
record = dict(launcher="mpirun", state="finished" if reason is None else "failed", reason=reason, rc=rc,
              t_launch=t0, t_mpirun_exit=t1, wall_s=round(t1 - t0, 3), logs=logs, command=cmd)
if os.environ.get("PLAIN_PREFIX"):
    record["command_prefix"] = os.environ["PLAIN_PREFIX"]
(run / "run.json").write_text(json.dumps(record, indent=1) + "\n")
PY
    log "${name} rc ${rc}$( (( rc != 124 )) || echo ": ended at its bound")"
}

# satellite_record RUN SINCE: after a run that may have grown, the nodes its hostfiles
# named beyond this job's (CPU type, memory) in satellite_nodes.txt, and Slurm's account
# of its satellite jobs since SINCE (submit, start, end, state) in satellites.txt.
# sacct's Reason leaves out Priority and Resources, so a satellite that pended on those
# shows None there: its pending reason is the manager's squeue line in manager.log.
satellite_record() {
    local run="$1" since="$2" hosts
    [[ -d "${out_dir}/${run}" && -n "${SLURM_JOB_ID:-}" ]] || return 0
    hosts="$(cat "${out_dir}/${run}"/hosts.seg* 2>/dev/null | awk '{print $1}' | sort -u |
             grep -vxF -f <(scontrol show hostnames "${SLURM_JOB_NODELIST}" 2>/dev/null) | paste -sd, - || true)"
    if [[ -n "${hosts}" ]]; then
        slurm_gap
        scontrol show node "${hosts}" > "${out_dir}/satellite_nodes.txt" 2>&1 || true
    fi
    slurm_gap
    sacct -X -P --name="mscouple-${SLURM_JOB_ID}" -S "${since}" \
        -o JobID,State,Submit,Start,End,Elapsed,NodeList,AllocCPUS,Reason > "${out_dir}/satellites.txt" 2>&1 || true
}
