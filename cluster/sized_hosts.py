#!/usr/bin/env python3
"""The hostfile of E3's sized ordinary launch (cluster/e3.sh, run plain_sized).

    python cluster/sized_hosts.py OUT_DIR RANKS

The nodes of this job and the CPUs it holds on each, in the job's order with
the node this script runs on first (the batch host, which has the GPU), from
the first of these that names them all:

  the parts of a heterogeneous job  SLURM_HET_SIZE and, per part,
        SLURM_JOB_NODELIST_HET_GROUP_<i> and
        SLURM_JOB_CPUS_PER_NODE_HET_GROUP_<i> (job_e3_sized.slurm: the GPU
        node, then the CPU nodes);
  an ordinary job                   SLURM_JOB_NODELIST and
        SLURM_JOB_CPUS_PER_NODE;
  scontrol's account of the job     OUT_DIR/scontrol.txt (lib_provenance:
        scontrol show job -d), its "Nodes=... CPU_IDs=..." lines, every part
        of a heterogeneous job included.

Writes OUT_DIR/hosts.plain_sized, an Open MPI hostfile as mscouple's manager
writes one for a segment over several nodes (SlurmPool.launch_hosts,
mscouple/elastic.py: "host slots=N", the first node one slot short, the core
the manager takes under mscouple and an ordinary one-node launch at the
derived start leaves idle, so RANKS md ranks take the cores they take in an
mscouple segment at that count on these nodes), and OUT_DIR/sized.json (the
hosts with their CPUs and slots, where they were read from, the md ranks).
Prints one line for the log. Exits 1 with the reason when the nodes cannot
be read, the batch host is not among them, or their slots do not place
RANKS md ranks and the GPU peer.

Standard library only; no Slurm call.
"""
import json
import os
import pathlib
import re
import socket
import sys


def expand_hostlist(text):
    """['n01', 'n02', 'gpu7'] from a Slurm hostlist such as 'n[01-02],gpu7' (one bracket group per name)."""
    hosts, depth, item = [], 0, ""
    for ch in (text or "").strip() + ",":
        if ch == "," and depth == 0:
            if item:
                hosts += expand_item(item)
            item = ""
            continue
        depth += (ch == "[") - (ch == "]")
        item += ch
    return hosts


def expand_item(item):
    m = re.fullmatch(r"([^\[\]]*)\[([^\[\]]+)\]([^\[\]]*)", item)
    if not m:
        if "[" in item or "]" in item:
            raise ValueError(f"cannot expand the host list '{item}'")
        return [item]
    head, body, tail = m.groups()
    out = []
    for part in body.split(","):
        lo, _, hi = part.partition("-")
        if not lo.isdigit() or (hi and not hi.isdigit()):
            raise ValueError(f"cannot expand the host list '{item}'")
        for k in range(int(lo), int(hi or lo) + 1):
            out.append(f"{head}{k:0{len(lo)}d}{tail}")
    return out


def expand_counts(text):
    """[64, 64, 32] from Slurm's per-node counts '64(x2),32'."""
    counts = []
    for item in (text or "").split(","):
        m = re.fullmatch(r"\s*(\d+)(?:\(x(\d+)\))?\s*", item)
        if not m:
            raise ValueError(f"cannot read the per-node counts '{text}'")
        counts += [int(m.group(1))] * int(m.group(2) or 1)
    return counts


def count_ids(text):
    """The number of CPUs in scontrol's CPU_IDs such as '0-63' or '0-15,32-47'."""
    total = 0
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        total += int(hi or lo) - int(lo) + 1
    return total


def paired(nodelist, cpus):
    hosts, counts = expand_hostlist(nodelist), expand_counts(cpus)
    if not hosts or len(hosts) != len(counts):
        raise ValueError(f"'{nodelist}' names {len(hosts)} nodes, '{cpus}' {len(counts)} counts")
    return list(zip(hosts, counts))


def from_environment(env):
    """([(host, cpus)], source) from the job's environment; (None, why not) when it does not name them."""
    size = env.get("SLURM_HET_SIZE")
    try:
        if size and int(size) > 1:
            nodes = []
            for i in range(int(size)):
                nodelist = env.get(f"SLURM_JOB_NODELIST_HET_GROUP_{i}")
                cpus = env.get(f"SLURM_JOB_CPUS_PER_NODE_HET_GROUP_{i}")
                if not nodelist or not cpus:
                    return None, f"part {i} of the heterogeneous job has no node list or CPU counts in the environment"
                nodes += paired(nodelist, cpus)
            return nodes, f"the environment of a heterogeneous job of {size} parts"
        if env.get("SLURM_JOB_NODELIST") and env.get("SLURM_JOB_CPUS_PER_NODE"):
            return paired(env["SLURM_JOB_NODELIST"], env["SLURM_JOB_CPUS_PER_NODE"]), "the job's environment"
    except ValueError as exc:
        return None, str(exc)
    return None, "the environment names no nodes (not in a Slurm job)"


def from_scontrol(path):
    """([(host, cpus)], source) from scontrol show job -d; (None, why not)."""
    try:
        text = pathlib.Path(path).read_text()
    except OSError:
        return None, f"{path} is missing"
    nodes = []
    try:
        for hostlist, ids in re.findall(r"^\s+Nodes=(\S+) CPU_IDs=(\S+)", text, re.M):
            nodes += [(host, count_ids(ids)) for host in expand_hostlist(hostlist)]
    except ValueError as exc:
        return None, str(exc)
    return (nodes, f"{pathlib.Path(path).name}") if nodes else (None, f"{path} has no Nodes= CPU_IDs= line")


def plan(nodes, ranks, here, per_task=1):
    """[(host, cpus, slots)] with the batch host first and one slot short; raises ValueError when it cannot be."""
    names = [h for h, _ in nodes]
    if len(set(names)) != len(names):
        raise ValueError(f"a node is named twice: {' '.join(names)}")
    short = [h.split(".")[0] for h in names]
    if here.split(".")[0] not in short:
        raise ValueError(f"this node, {here}, is not among the job's nodes ({' '.join(names)})")
    first = short.index(here.split(".")[0])
    ordered = [nodes[first]] + nodes[:first] + nodes[first + 1:]
    hosts = [(h, cpus, cpus // per_task - (1 if i == 0 else 0)) for i, (h, cpus) in enumerate(ordered)]
    if any(slots < 1 for _, _, slots in hosts):
        raise ValueError(f"a node holds no slot: {hosts}")
    total = sum(slots for _, _, slots in hosts)
    if total < ranks + 1:
        raise ValueError(f"{total} slots on {len(hosts)} node(s) do not place {ranks} md ranks and the GPU peer")
    return hosts


def main(argv, env=None, here=None):
    if len(argv) != 3 or not argv[2].isdigit() or int(argv[2]) < 1:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    env = os.environ if env is None else env
    out, ranks = pathlib.Path(argv[1]), int(argv[2])
    nodes, source = from_environment(env)
    if nodes is None:
        why = source
        nodes, source = from_scontrol(out / "scontrol.txt")
        if nodes is None:
            print(f"sized_hosts.py: {why}; {source}", file=sys.stderr)
            return 1
    try:
        hosts = plan(nodes, ranks, here or socket.gethostname(), int(env.get("SLURM_CPUS_PER_TASK") or 1))
    except ValueError as exc:
        print(f"sized_hosts.py: {exc} (read from {source})", file=sys.stderr)
        return 1
    (out / "hosts.plain_sized").write_text("".join(f"{h} slots={slots}\n" for h, _, slots in hosts))
    record = dict(ranks=ranks, source=source, nodes=len(hosts), cpus=sum(c for _, c, _ in hosts),
                  slots=sum(s for _, _, s in hosts), hosts=[list(h) for h in hosts])
    (out / "sized.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"{ranks} md ranks and the GPU peer over {len(hosts)} node(s), {record['slots']} slots of {record['cpus']} "
          f"CPUs ({', '.join(f'{h} {s}' for h, _, s in hosts)}); read from {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
