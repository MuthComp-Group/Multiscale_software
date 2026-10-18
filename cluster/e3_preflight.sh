#!/usr/bin/env bash
# E3's pre-flight (README section 8), on the login node right before
# submitting: every check the 2026-10-16 review of E3 proposed. Slurm queries
# and sbatch --test-only only, nothing submitted, one Slurm call a minute as
# Palmetto asks of Slurm commands in a script: about 15 minutes in all. The
# output goes to the terminal and to cluster/results/e3_preflight_<date>.txt;
# copy that back with the E3 results.
#
#   bash cluster/e3_preflight.sh
#
# The node scan is read with mscouple's own rule (elastic.node_offer, the
# venv's Python, no module needed): the whole idle nodes and spare cores the
# pool would offer now, for a base job shaped as job_e3.slurm asks (partition
# work1, one CPU per task, 64G over 64 CPUs: 1024 MB per CPU) on a node
# carrying the fabrics of E3_BASE (default node0288, E1's base node). Then the
# growth steps E3's controller would ask for (126, 190, 242, ... md ranks),
# planned one after the other on that scan as if every satellite started:
# which nodes, CPU types and partitions the run would grow into now.
#
# E3_PREFLIGHT_SSH=1 adds the one check that runs something: a 1-core,
# 5-minute job on the spare-core node the pool would use first, an ssh into
# it while it runs (pam_slurm_adopt there; E3's first job confirmed it on
# spare cores of CPU-only nodes, a GPU node's spare cores are untried), then
# its cancellation.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"
[[ -z "${SLURM_JOB_ID:-}" ]] || { echo "e3_preflight.sh: run it on the login node, not in a job" >&2; exit 1; }
python="${MSC_VENV:-${HOME}/venvs/mscouple}/bin/python"
[[ -x "${python}" ]] || python=python3
base="${E3_BASE:-node0288}"
mkdir -p cluster/results
out="cluster/results/e3_preflight_$(date +%Y%m%d_%H%M%S).txt"
work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
exec > >(tee "${out}") 2>&1

last=0
gap() {   # at least 60 s between Slurm calls
    local wait=$(( last + 60 - $(date +%s) ))
    (( wait <= 0 )) || sleep "${wait}"
    last="$(date +%s)"
}
check() {   # check TITLE HINT CMD...: one Slurm call, its output and exit code
    local title="$1" hint="$2" rc=0
    shift 2
    gap
    printf '\n=== %s\n# %s\n$ %s\n' "${title}" "${hint}" "$*"
    "$@" || rc=$?
    (( rc == 0 )) || echo "(exit code ${rc})"
}

echo "E3 pre-flight $(date '+%F %T') on $(hostname -s), repository ${repo_root}"
printf '\n=== code\n# expect cluster-gate-a at the latest pushed commit; no modified tracked file\n'
git log -1 --oneline || true
git status --short | head || true

check "base job" "'Job N to start at T using 64 processors on nodes X': accepted, T the expected wait; an error names the option to fix" \
    sbatch --test-only cluster/job_e3.slurm
check "your jobs" "nothing else running or pending (limits count them; pam_slurm_adopt adopts an ssh into your newest job on a node); no leftover mscouple-<J> satellite" \
    squeue -u "${USER}" -h -o '%i %j %P %T %C %L %N %R'
check "limits with use" "limit(used): cpu= in GrpTRES or MaxTRESPU, GrpTRESRunMins, MaxJobsPU; growth to 442 md ranks needs ~380 satellite CPUs beyond the base 64, 7-8 running jobs and ~70,000 CPU-minutes (satellites ask ~160 min each); N/A means no limit" \
    scontrol show assoc_mgr users="${USER}" flags=assoc,qos
gap
printf '\n=== associations\n# configured per-user limits; empty fields mean none\n'
sacctmgr -nP show assoc user="${USER}" format=account,partition,qos,defaultqos,grptres,grptresrunmins,maxtres,maxtresrunmins,maxjobs,maxsubmit,maxwall \
    | tee "${work}/assoc.txt" || echo "(exit code $?)"
accounts="$(cut -d'|' -f1 "${work}/assoc.txt" | sort -u | paste -sd, -)"
if [[ -n "${accounts}" ]]; then
    check "account-wide limits" "an account GrpTRES cpu= limit is shared with the group's running jobs" \
        sacctmgr -nP show assoc account="${accounts}" format=account,user,grptres,grptresrunmins,grpjobs,grpsubmit
fi
gap
printf '\n=== QOS\n# caps of QOS normal (E1 ran under it) and of the partition QOS below; DenyOnLimit in flags: a satellite past a limit is refused at sbatch rather than left pending\n'
if ! sacctmgr -nP show qos format=name,grptres,grptresrunmins,maxtres,maxtrespu,maxtresrunminspu,maxjobspu,maxsubmitpu,maxwall,preempt,preemptmode,flags; then
    gap
    echo "(a field name was refused; the shorter list)"
    sacctmgr -nP show qos format=name,grptres,maxtrespu,maxjobspu,maxsubmitpu,maxwall,flags || echo "(exit code $?)"
fi
check "partition" "QoS= names a partition QOS (see above); MaxTime >= 2:45; MaxCPUsPerNode and MaxMemPerCPU must allow 54 cores at 1024 MB; PriorityTier and PreemptMode: the preemption rules" \
    scontrol show partition work1
gap
printf '\n=== scheduler\n# bf_interval + bf_max_time = 300 gives the 320 s satellite wait and the 340 s acquisition bound E3 was sized with; MessageTimeout >= 30 s can outlast the pool'"'"'s 30 s sbatch timeout (an orphan satellite); KillWait >= ~10 s lets the manager cancel satellites when the job is cancelled\n'
scontrol show config > "${work}/config.txt" || echo "(exit code $?)"
grep -E '^(SchedulerType|SchedulerParameters|PreemptType|PreemptMode|MessageTimeout|KillWait) ' "${work}/config.txt" || true
check "reservations" "'No reservations in the system' settles it; one on work1 nodes starting within ~3 h blocks satellites there (they ask the job's time left, ~160 min)" \
    scontrol show reservation
gap
printf '\n=== nodes the pool would offer now (mscouple elastic.node_offer on one scontrol -o show node)\n'
scontrol -o show node > "${work}/nodes.txt" || echo "(exit code $?)"
"${python}" - "${repo_root}" "${work}/nodes.txt" "${work}/config.txt" "${base}" "${work}/first.txt" <<'PY'
import collections, re, sys
sys.path.insert(0, sys.argv[1])
from mscouple import elastic

nodes = elastic.parse_nodes(open(sys.argv[2]).read())
config = open(sys.argv[3]).read()
base, first_path = sys.argv[4], sys.argv[5]
by_name = {n["NodeName"]: n for n in nodes}
GENERAL = {"work1", "interact", "scron"}     # E1's satellite node0425 was in these alone


def chip(n):
    return ",".join(f for f in n.get("ActiveFeatures", "").split(",") if f.startswith("chip_type_")) or "?"


def owners(n):
    others = [p for p in n.get("Partitions", "").split(",") if p and p not in GENERAL]
    return f"; also in {','.join(others)}" if others else ""


if base not in by_name:
    sys.exit(f"E3_BASE {base} is not in the node scan")
# the pool as in the job: its fabrics are the features of the job's matching-OR constraint that the
# base node carries (Palmetto adds this constraint to every job; E1's scontrol.txt)
CONSTRAINT = "interconnect_10ge|interconnect_25ge|interconnect_fdr|interconnect_hdr|interconnect_ndr"
pool = elastic.SlurmPool(
    env={"SLURM_JOB_ID": "0", "SLURM_JOB_PARTITION": "work1", "SLURM_CPUS_PER_TASK": "1",
         "SLURM_MEM_PER_CPU": "1024", "SLURM_JOB_NODELIST": base, "SLURM_TASKS_PER_NODE": "64"},
    runner=lambda args, timeout=None: {
        ("sinfo", "--version"): "slurm",
        ("scontrol", "-o", "show", "node"): open(sys.argv[2]).read(),
        ("scontrol", "show", "config"): config,
        ("scontrol", "show", "job", "0"): f"Features=[{CONSTRAINT}]",
        ("scontrol", "show", "hostnames", base): base,
    }.get(tuple(args), ""),
    say=lambda *a: None)
whole, spare = pool.scan()
print(f"# fabrics a satellite must carry (those of the job's constraint that {base} carries): "
      f"{', '.join(pool.fabric or [])}; satellite wait {pool.grace_s:.0f} s")
print(f"# whole idle nodes: {len(whole)}, {sum(o['slots'] for o in whole)} slots (best fit takes the smallest "
      f"that covers a step, in this order among equal sizes)")
for o in whole:
    n = by_name[o["name"]]
    print(f"  {o['name']}: {o['slots']} slots, {n.get('CPUTot')} CPUs, {chip(n)}, State={n.get('State')}{owners(n)}")
print(f"# spare cores: {len(spare)} nodes, {sum(o['slots'] for o in spare)} slots (most spare first); the first 15:")
for o in spare[:15]:
    n = by_name[o["name"]]
    gpus = elastic.gpu_count(n.get("CfgTRES"), n.get("Gres"))
    used = elastic.gpu_count(n.get("AllocTRES"), n.get("GresUsed"))
    print(f"  {o['name']}: {o['slots']} spare slots of {n.get('CPUTot')} CPUs, {chip(n)}, GPUs {used}/{gpus} in use, "
          f"State={n.get('State')}{owners(n)}")
offered = whole + spare
exposed = sum(1 for o in offered if owners(by_name[o["name"]]))
print(f"# offered nodes also in a partition other than {', '.join(sorted(GENERAL))} (owner jobs there can "
      f"preempt a work1 job, a whole node at a time): {exposed} of {len(offered)}")
idle_parts = collections.Counter(n.get("Partitions", "") for n in nodes if n.get("State") == "IDLE")
print("# IDLE nodes by partition list: " + "; ".join(f"{k or '-'} {v}" for k, v in idle_parts.most_common(8)))

# the growth steps, planned one after the other as if each satellite started
print("# growth steps as the manager asks them (md ranks; slots asked = ranks - held slots + 2):")
first = {}
for pick in (126, 190, 242, 286, 374, 442, 506, 638):
    need = pick - (pool.held_slots() - 2)
    if need <= 0:
        print(f"  {pick}: covered by the {pool.held_slots()} slots held")
        continue
    plans = pool.plan(need)
    if not plans:
        print(f"  {pick}: no offer left")
        break
    took = []
    for kind, _, chosen, asked in plans:
        left, hosts = asked, []
        for o in chosen:
            n = min(o["slots"], left) if kind == "spare" else o["slots"]
            left -= n
            hosts.append((o["name"], n))
            first.setdefault(kind, (o["name"], o["slots"], o["threads"]))
            took.append(f"{o['name']} {n} ({kind}, {chip(by_name[o['name']])}{owners(by_name[o['name']])})")
        pool.satellites.append(dict(job=f"sim{pick}{kind}", kind=kind, hosts=hosts))
    # beside a plan with whole idle nodes the pool also asks for spare cores for all the slots on other
    # nodes and keeps the first to start (the whole nodes when both do): shown, not added to the slots held
    alt = pool.alternative(need, plans)
    if alt:
        first.setdefault("spare", (alt[2][0]["name"], alt[2][0]["slots"], alt[2][0]["threads"]))
    hosts = 1 + len(pool.satellite_hosts())
    print(f"  {pick}: +{need} slots -> {', '.join(took)}; {hosts} hosts, {pool.held_slots()} slots held"
          + (f"; alternative {', '.join(o['name'] for o in alt[2])} (spare, "
             f"{', '.join(sorted({chip(by_name[o['name']]) for o in alt[2]}))})" if alt else ""))
with open(first_path, "w") as f:
    for kind in ("whole", "spare"):
        if kind in first:
            f.write(f"{kind} {first[kind][0]} {first[kind][1]} {first[kind][2]}\n")
PY

satellite_test() {   # satellite_test KIND [TIME...]: sbatch --test-only shaped as the pool asks for its first offer
    local kind="$1" name slots threads hint times
    shift
    times=("${@:---time=160}")
    read -r _ name slots threads < <(grep "^${kind} " "${work}/first.txt" || true) || true
    if [[ -z "${name:-}" ]]; then
        printf '\n=== %s satellite\n# no %s offer now\n' "${kind}" "${kind}"
        return 0
    fi
    hint="'to start at' about now: a satellite there starts within the 320 s wait; a later time: that node is promised elsewhere within the time asked (the pool passes it over after one full wait, and asks for spare cores alongside it); an error: the request is refused"
    [[ "${kind}" == spare ]] && hint="${hint}; spare cores of a GPU node: whether Palmetto admits CPU-only jobs there, never tried"
    [[ "${times[*]}" == --time=160 ]] || hint="the same with ${times[*]}: an error names an option Palmetto refuses; an earlier 'to start at' than with --time=160 alone means a shorter limit lets backfill start it sooner"
    check "${kind} satellite on ${name} (${times[*]})" "${hint}" \
        sbatch --test-only --partition=work1 --nodes=1 --nodelist="${name}" --ntasks="${slots}" --cpus-per-task=1 \
        --mem-per-cpu=1024 "${times[@]}" --no-requeue --output=/dev/null \
        $( (( threads > 1 )) && echo --hint=nomultithread ) --wrap=true
}
satellite_test whole
# since 2026-10-17 a satellite also asks --time-min, the run's time left at the count held
# (about 45 min at E3's first growth decision), so backfill may start it on nodes held for
# a later job; both forms, as the pool sends it and as a plain short limit
satellite_test whole --time=160 --time-min=45
satellite_test whole --time=45
satellite_test spare
nodes_named="$(awk '{print $2}' "${work}/first.txt" | paste -sd, -)"
if [[ "${nodes_named}" == *,* ]]; then
    gap
    printf '\n=== node list\n# 2: scontrol takes the comma list satellite_record passes (E1 passed one node)\n'
    scontrol show node "${nodes_named}" | grep -c '^NodeName=' || true
fi
printf '\n=== disk\n# E3 writes about 0.2-0.3 GB, its trajectories about 90 MB per run\n'
df -h "${repo_root}" "${HOME}" || true

if [[ "${E3_PREFLIGHT_SSH:-0}" == 1 ]]; then
    read -r _ name _ _ < <(grep "^spare " "${work}/first.txt" || true) || true
    if [[ -n "${name:-}" ]]; then
        gap
        printf '\n=== ssh into a job on %s\n# ok unlimited: mpirun can start its daemons there\n' "${name}"
        job="$(sbatch --parsable --partition=work1 --nodelist="${name}" --ntasks=1 --cpus-per-task=1 --mem-per-cpu=1024 \
               --time=5 --no-requeue --output=/dev/null --job-name=e3-preflight-ssh --wrap='sleep 240' || true)"
        job="${job%%;*}"
        state=
        for _ in 1 2 3 4; do
            [[ -n "${job}" ]] || break
            gap
            state="$(squeue -h -j "${job}" -o %T || true)"
            [[ "${state}" == RUNNING ]] && break
        done
        if [[ "${state}" == RUNNING ]]; then
            ssh -o BatchMode=yes -o ConnectTimeout=10 "${name}" 'echo ok $(ulimit -l)' || echo "(ssh failed: $?)"
        else
            echo "job ${job:-not submitted} not running after 4 minutes (state ${state:-unknown})"
        fi
        if [[ -n "${job}" ]]; then
            gap
            scancel "${job}" || true
        fi
    fi
fi
echo
echo "written to ${out}"
