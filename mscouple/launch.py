"""Command line of `python -m mscouple`: an mpirun line with `-np auto`.

    python -m mscouple [--run-dir DIR] [mpirun options] \\
        -np auto lmp [LAMMPS options] -in in.cpu_peer : \\
        -np 1    lmp -k on g 1 -sf kk [LAMMPS options] -in in.gpu_peer

The line is the MPMD mpirun command a user would type for the two coupled
scripts, with `mpirun` replaced by `python -m mscouple`. The malleable peer is
the one written `-np auto`; without `auto`, it is the first peer that does not
request a GPU (`-k on ... g N`, `-sf gpu`, `-pk gpu`), starting at its `-np`.
When the peer written `-np auto` requests a GPU, that peer grows instead, by
whole GPU nodes like the base node, one rank per GPU (GPU-node growth); the
other peer then runs on CPU ranks: written `-np auto` as well, it takes up to
the cores of the nodes the GPU peer runs on (all but the GPU ranks' and the
manager's), keeping its count while the GPU peer stays the slower; written
`-np N`, it keeps N ranks.
The executable of each app context selects the LAMMPS build: the driver loads
the shared library `liblammps.so` found beside it. Peer names come from the
script names (`in.md` -> md). Everything else is passed through unchanged:
options before the first `-np` go to mpirun, options between `-np N` and the
executable go to that app context, and everything after the executable goes
to LAMMPS.

Output goes to DIR: one `segNN/` directory per segment with the peers' logs
and output files, plus manager.log, segments.jsonl, decisions.jsonl and
run.json (the run's identity, state and verified checkpoints). The default
DIR is `mscouple-<peer>-<peer>-<id>` in the current directory, named after
the two scripts and the first digits of the run's identity (a hash of the
scripts, the files they read and the LAMMPS options). The same command
started again, for example by a resubmitted batch job, continues the run
there from its last verified checkpoint when that run did not finish;
otherwise, or while another mscouple process holds it, it starts in a new
directory with the next free suffix (`mscouple-md-dpd-<id>-2`). A DIR named
with --run-dir is continued under the same conditions and refused otherwise
when it is not empty.
"""

import importlib.util
import os
import pathlib
import shutil
import sys

NP_FLAGS = ("-np", "-n", "--np", "-c")
# Developer options for mechanism tests; not part of the user interface.
# --safety-interval SECONDS replaces the derived 30-60 min safety interval and the work
# exposed at the run's end, so what rides on a safety boundary (the start snap, the
# probe) is tested in minutes; a verification still holds a boundary off as in production.
TEST_OPTIONS = ("--boundaries", "--ranks-at", "--window", "--safety-interval")
# Developer switches without a value, same status. --no-grow keeps a SLURM run
# on the slots its job holds (no satellite jobs), for calibration sweeps and
# static-reservation comparisons; with --boundaries past the run's end it runs
# the scripts once at -np N with no controller and no relaunch.
TEST_FLAGS = ("--no-grow",)


def usage():
    return __doc__.split("\n\n")[1]


def script_name(lammps_args):
    for flag in ("-in", "-i"):
        if flag in lammps_args:
            i = lammps_args.index(flag)
            if i + 1 < len(lammps_args):
                return lammps_args[i + 1]
    return None


def peer_name(script, taken):
    """md from in.md, md.in or md.lmp; unique among the peers."""
    base = pathlib.Path(script).name
    if base.startswith("in.") and len(base) > 3:
        name = base[3:]
    else:
        name = base.rsplit(".", 1)[0] if "." in base else base
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "peer"
    unique, k = name, 1
    while unique in taken:
        k += 1
        unique = f"{name}{k}"
    return unique


def requests_gpu(lammps_args):
    """True when the LAMMPS options ask for a GPU (Kokkos with g > 0 or the GPU package)."""
    a = [x.lower() for x in lammps_args]
    for i, x in enumerate(a):
        if x in ("-k", "-kokkos") and i + 1 < len(a) and a[i + 1] == "on":
            j = i + 2
            while j + 1 < len(a) and not a[j].startswith("-"):
                if a[j] == "g" and a[j + 1].isdigit() and int(a[j + 1]) > 0:
                    return True
                j += 2
        if x in ("-sf", "-suffix", "-pk", "-package") and i + 1 < len(a) and a[i + 1] == "gpu":
            return True
    return False


def find_executable(token):
    path = shutil.which(token) if "/" not in token else token
    if path and os.path.isfile(path) and os.access(path, os.X_OK):
        return pathlib.Path(path).resolve()
    return None


def library_for(executable):
    """Shared LAMMPS library built alongside the executable, '' if none (use the module's)."""
    folder = executable.parent
    for name in ("liblammps.so", "liblammps.so.0", "liblammps.dylib"):
        if (folder / name).exists():
            return str((folder / name).resolve())
    suffixed = sorted(folder.glob("liblammps*.so*"))
    return str(suffixed[0].resolve()) if suffixed else ""


def parse_block(tokens, index):
    """One app context: -np N [app mpirun options] EXE [LAMMPS options]."""
    if not tokens or tokens[0] not in NP_FLAGS or len(tokens) < 2:
        raise SystemExit(f"app context {index + 1} must start with -np N (or -np auto)")
    count = tokens[1]
    rest = tokens[2:]
    exe_at = None
    for i, t in enumerate(rest):
        if not t.startswith("-") and find_executable(t):
            exe_at = i
            break
    if exe_at is None:
        raise SystemExit(f"app context {index + 1}: no LAMMPS executable found in {' '.join(rest)}")
    executable = find_executable(rest[exe_at])
    lammps_args = rest[exe_at + 1:]
    if script_name(lammps_args) is None:
        raise SystemExit(f"app context {index + 1}: LAMMPS options must contain -in SCRIPT")
    if count == "auto":
        ranks = None
    elif count.isdigit() and int(count) > 0:
        ranks = int(count)
    else:
        raise SystemExit(f"app context {index + 1}: -np must be a positive integer or auto, not {count}")
    lib = library_for(executable)
    return dict(ranks=ranks, auto=ranks is None, app_opts=rest[:exe_at], executable=str(executable),
                lib=lib, args=lammps_args, gpu=requests_gpu(lammps_args))


def parse(argv):
    """(options, mpirun options, peers) from the command line."""
    options = {"run_dir": None, "boundaries": [], "ranks_at": {}, "window": None, "grow": True,
               "safety_s": None}
    argv = list(argv)
    mpirun_opts = []
    i = 0
    while i < len(argv) and argv[i] not in NP_FLAGS:
        a = argv[i]
        if a in ("-h", "--help"):
            print(__doc__)
            raise SystemExit(0)
        if a == "--run-dir":
            options["run_dir"] = argv[i + 1]
            i += 2
            continue
        if a in TEST_FLAGS:
            options["grow"] = False
            i += 1
            continue
        if a in TEST_OPTIONS:
            value = argv[i + 1]
            if a == "--boundaries":
                options["boundaries"] = [int(c) for c in value.split(",") if c.strip()]
            elif a == "--ranks-at":
                options["ranks_at"] = {int(c): int(n) for c, n in
                                       (item.split("=") for item in value.split(",") if item.strip())}
            elif a == "--safety-interval":
                options["safety_s"] = float(value)
            else:
                options["window"] = int(value)
            i += 2
            continue
        mpirun_opts.append(a)
        i += 1
    blocks, current = [], []
    for a in argv[i:]:
        if a == ":":
            blocks.append(current)
            current = []
        else:
            current.append(a)
    blocks.append(current)
    if len(blocks) != 2:
        raise SystemExit("expected two app contexts separated by ':'\n\n" + usage())
    peers = [parse_block(b, k) for k, b in enumerate(blocks)]
    autos = [p for p in peers if p["auto"]]
    gpu_autos = [p for p in autos if p["gpu"]]
    if len(autos) > 1 and not (len(gpu_autos) == 1 and len(autos) == 2):
        raise SystemExit("only one peer can be -np auto; the other keeps its rank count")
    if gpu_autos:
        # GPU-node growth: the GPU peer grows by GPU nodes, the other runs on their cores
        malleable = gpu_autos[0]
        if any(p["gpu"] for p in peers if p is not malleable):
            raise SystemExit("with -np auto on a GPU peer, the other peer must run on CPU ranks: it takes the "
                             "cores of the GPU nodes")
    elif autos:
        malleable = autos[0]
    else:
        cpu_only = [p for p in peers if not p["gpu"]]
        if not cpu_only:
            raise SystemExit("write -np auto for the peer whose CPU ranks mscouple should choose")
        malleable = cpu_only[0]
    taken = set()
    for p in peers:
        p["malleable"] = p is malleable
        if gpu_autos and not p["malleable"] and p["auto"]:
            p["follows"] = True       # the CPU peer of GPU-node growth: up to the cores of the nodes in use
        elif not p["malleable"] and p["ranks"] is None:
            raise SystemExit("the fixed peer needs an explicit -np N")
        p["name"] = peer_name(script_name(p["args"]), taken)
        taken.add(p["name"])
    return options, mpirun_opts, peers


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    options, mpirun_opts, peers = parse(argv)
    missing = [m for m in ("lammps", "mpi4py") if importlib.util.find_spec(m) is None]
    if missing:
        raise SystemExit(f"{sys.executable} cannot import {', '.join(missing)}; install the LAMMPS "
                         f"Python module (cmake --build BUILD --target install-python) and mpi4py")
    for p in peers:
        if not p["lib"]:
            print(f"[mscouple] note: no liblammps.so beside {p['executable']}; peer {p['name']} "
                  f"uses the lammps Python module's own library", flush=True)
    from .manager import Manager
    run_dir, continuing, lock = choose_run_dir(options["run_dir"], peers)
    if continuing:
        print(f"[mscouple] continuing the unfinished run in {run_dir}", flush=True)
    return Manager(peers, run_dir, mpirun_opts=mpirun_opts, window=options["window"],
                   boundaries=options["boundaries"], ranks_at=options["ranks_at"],
                   grow=options["grow"], continuation=continuing, lock=lock,
                   safety_s=options["safety_s"]).run()


def choose_run_dir(named, peers, workdir=None):
    """(run directory, continue the run in it, lock descriptor) for --run-dir `named` or the default.

    The directory's lock is taken here and handed to the manager, so two
    starts at once cannot both pick one directory. A named directory that
    exists and is not empty must hold a continuable run (manager.continuable:
    unfinished, same scripts, inputs and LAMMPS options, a verified
    checkpoint pair, no manager running); the default follows
    manager.claim_run_dir.
    """
    from .manager import claim_run_dir, continuable, lock_run_dir, run_identity, unused_dir
    workdir = pathlib.Path(workdir or os.getcwd())
    identity = run_identity(peers, workdir)
    if not named:
        return claim_run_dir(workdir, peers, identity)
    path = workdir / named
    if path.exists() and not path.is_dir():
        raise SystemExit(f"run directory {named} exists and is not a directory")
    fresh = unused_dir(path)
    if not fresh:
        ok, why = continuable(path, identity)
        if not ok:
            raise SystemExit(f"run directory {named} exists, is not empty and cannot be continued: {why}")
    path.mkdir(parents=True, exist_ok=True)
    return path, not fresh, lock_run_dir(path)
